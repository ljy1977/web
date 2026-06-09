import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import trimesh
import numpy as np
import base64
import json
import requests
import sqlite3
import datetime
import re

# ==========================================
# 1. 全局配置与状态初始化
# ==========================================
st.set_page_config(page_title="智创空间 - 通用技术实践平台", layout="wide", page_icon="🚀")

st.markdown("""
<style>
    .stApp { font-family: 'PingFang SC', 'Microsoft YaHei', sans-serif; }
    .main .block-container { padding-top: 2rem; }
    h1, h2, h3 { color: #1E3A8A; font-weight: 600; }
    .stMetric { background-color: #F8FAFC; padding: 15px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
</style>
""", unsafe_allow_html=True)

# ----------------- 登录状态初始化 -----------------
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.username = ""
    st.session_state.role = ""  # 'admin' or 'student'

# ----------------- 业务数据初始化 -----------------
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "chat_rounds" not in st.session_state:
    st.session_state.chat_rounds = 0
if "student_data" not in st.session_state:
    st.session_state.student_data = {
        "sketch_uploaded": False,
        "sketch_scores": None,
        "simulation_done": False,
        "simulation_data": None
    }
# 3D 组装状态记录
if "part_offsets" not in st.session_state:
    st.session_state.part_offsets = {}
if "assembly_confirmed" not in st.session_state:
    st.session_state.assembly_confirmed = False
# 记录 AI 学伴是否处于全屏状态
if "chat_fullscreen" not in st.session_state:
    st.session_state.chat_fullscreen = False

# ==========================================
# 2. 数据库配置与 CRUD 基础函数
# ==========================================
DB_FILE = "zhichuang.db"


def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    # 日志表
    c.execute('''
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            action_type TEXT,
            content TEXT
        )
    ''')
    # 用户表
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            password TEXT,
            role TEXT
        )
    ''')
    # 学生状态存储表 (新增：持久化保存学生进度)
    c.execute('''
        CREATE TABLE IF NOT EXISTS student_states (
            username TEXT PRIMARY KEY,
            state_json TEXT
        )
    ''')

    # 默认创建超管账号
    c.execute("SELECT * FROM users WHERE username='admin'")
    if not c.fetchone():
        c.execute("INSERT INTO users (username, password, role) VALUES ('admin', 'admin123', 'admin')")
    # 为了方便测试，初始化一个学生账号
    c.execute("SELECT * FROM users WHERE username='stu1'")
    if not c.fetchone():
        c.execute("INSERT INTO users (username, password, role) VALUES ('stu1', '123456', 'student')")

    conn.commit()
    conn.close()


def insert_log(action_type, content):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    user_action = f"[{st.session_state.username}] {action_type}"
    c.execute("INSERT INTO logs (timestamp, action_type, content) VALUES (?, ?, ?)", (now, user_action, content))
    conn.commit()
    conn.close()


def get_all_logs():
    conn = sqlite3.connect(DB_FILE)
    df = pd.read_sql_query("SELECT * FROM logs ORDER BY id DESC", conn)
    conn.close()
    return df


def clear_all_logs():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM logs")
    conn.commit()
    conn.close()


# ----------------- 新增：状态同步机制 -----------------
def save_student_state(username, state_dict):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    state_json = json.dumps(state_dict, ensure_ascii=False)
    c.execute("REPLACE INTO student_states (username, state_json) VALUES (?, ?)", (username, state_json))
    conn.commit()
    conn.close()


def load_student_state(username):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT state_json FROM student_states WHERE username=?", (username,))
    res = c.fetchone()
    conn.close()
    if res:
        return json.loads(res[0])
    return None


def sync_state_to_db():
    """将内存中的当前学生状态同步保存到数据库"""
    if st.session_state.logged_in and st.session_state.role == 'student':
        state_dict = {
            "chat_rounds": st.session_state.chat_rounds,
            "student_data": st.session_state.student_data,
            "chat_history": st.session_state.chat_history
        }
        save_student_state(st.session_state.username, state_dict)


init_db()

# ==========================================
# 3. 登录拦截与鉴权 (连接数据库)
# ==========================================
if not st.session_state.logged_in:
    st.markdown("<h1 style='text-align: center;'>🚀 智创空间 - 身份认证</h1>", unsafe_allow_html=True)
    st.markdown("<p style='text-align: center;'>请输入您的账号密码以访问通用技术实践平台</p>", unsafe_allow_html=True)

    col1, col2, col3 = st.columns([1, 1.5, 1])
    with col2:
        with st.form("login_form"):
            user_input = st.text_input("用户名")
            pwd_input = st.text_input("密码", type="password")
            submitted = st.form_submit_button("登录系统", use_container_width=True)

            if submitted:
                conn = sqlite3.connect(DB_FILE)
                c = conn.cursor()
                c.execute("SELECT role FROM users WHERE username=? AND password=?", (user_input, pwd_input))
                user_res = c.fetchone()
                conn.close()

                if user_res:
                    st.session_state.logged_in = True
                    st.session_state.username = user_input
                    st.session_state.role = user_res[0]

                    # --- 核心：登录成功后恢复学生历史状态 ---
                    if user_res[0] == 'student':
                        state = load_student_state(user_input)
                        if state:
                            st.session_state.chat_rounds = state.get("chat_rounds", 0)
                            st.session_state.chat_history = state.get("chat_history", [])
                            st.session_state.student_data = state.get("student_data", {
                                "sketch_uploaded": False,
                                "sketch_scores": None,
                                "simulation_done": False,
                                "simulation_data": None
                            })

                    st.rerun()
                else:
                    st.error("用户名或密码错误，请联系管理员！")
    st.stop()  # 阻止未登录用户渲染后续代码


# ==========================================
# 4. 核心 AI 接口
# ==========================================
def get_ai_response(prompt_text, base64_image=None):
    url = "https://ark.cn-beijing.volces.com/api/v3/responses"
    headers = {
        "Authorization": "Bearer ark-1eb8c064-9aa9-4ed9-ad60-790b6aa8d460-20fe4",
        "Content-Type": "application/json"
    }

    content_list = []
    if base64_image:
        content_list.append({
            "type": "input_image",
            "image_url": f"data:image/jpeg;base64,{base64_image}"
        })
    content_list.append({"type": "input_text", "text": prompt_text})

    payload = {
        "model": "doubao-seed-2-0-pro-260215",
        "input": [{"role": "user", "content": content_list}]
    }

    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
        res_json = response.json()

        if "output" in res_json:
            if isinstance(res_json["output"], list):
                for item in res_json["output"]:
                    if item.get("type") == "message" and "content" in item:
                        for c in item["content"]:
                            if c.get("type") == "output_text":
                                return c.get("text", "")
            elif isinstance(res_json["output"], dict) and "text" in res_json["output"]:
                return res_json["output"]["text"]

        if "choices" in res_json and len(res_json["choices"]) > 0:
            return res_json["choices"][0]["message"]["content"]

        return str(res_json)
    except Exception as e:
        st.error(f"API 调用失败: {e}")
        st.stop()


def extract_json_from_text(text):
    text = text.strip()
    backticks = chr(96) * 3
    pattern = backticks + r"(?:json)?(.*?)" + backticks
    match = re.search(pattern, text, re.DOTALL)
    if match:
        text = match.group(1).strip()
    try:
        return json.loads(text)
    except Exception as e:
        cleaned_text = text.replace('“', '"').replace('”', '"').replace('：', ':')
        try:
            start = cleaned_text.find('{')
            end = cleaned_text.rfind('}')
            if start != -1 and end != -1:
                return json.loads(cleaned_text[start:end + 1])
        except:
            pass
        raise e


# ==========================================
# 5. 侧边栏导航与 AI 学伴
# ==========================================
with st.sidebar:
    st.markdown(f"**欢迎回来, {st.session_state.username}**")
    if st.button("🚪 退出登录"):
        st.session_state.clear()
        st.rerun()
    st.markdown("---")

    # 根据角色显示不同菜单
    if st.session_state.role == "admin":
        pages = ["👀 教师数据看板", "👥 账号管理", "1. AI 草图诊断", "2. 3D 虚拟仿真与测试", "3. 多维学情评价看板",
                 "🗄️ 数据库后台管理"]
    else:
        pages = ["1. AI 草图诊断", "2. 3D 虚拟仿真与测试", "3. 多维学情评价看板"]

    page_selection = st.radio("导航菜单", pages)
    st.markdown("---")

    st.markdown("### 💬 智创 AI 学伴")

    # 全屏切换按钮
    btn_text = "🚪 退出全屏对话" if st.session_state.chat_fullscreen else "⛶ 全屏阅读/对话"
    if st.button(btn_text, use_container_width=True):
        st.session_state.chat_fullscreen = not st.session_state.chat_fullscreen
        st.rerun()

    # 如果处于全屏模式，侧边栏隐藏小聊天框
    if not st.session_state.chat_fullscreen:
        chat_container = st.container(height=300)
        with chat_container:
            for msg in st.session_state.chat_history:
                with st.chat_message(msg["role"]):
                    st.write(msg["content"])

        prompt = st.chat_input("有疑问？问问学伴...")
        if prompt:
            st.session_state.chat_rounds += 1
            st.session_state.chat_history.append({"role": "user", "content": prompt})
            insert_log("User Chat", prompt)
            sync_state_to_db()  # 同步状态

            with chat_container:
                with st.chat_message("user"): st.write(prompt)
                with st.chat_message("assistant"):
                    with st.spinner("思考中..."):
                        response = get_ai_response(prompt)
                        st.write(response)

            st.session_state.chat_history.append({"role": "assistant", "content": response})
            insert_log("AI Reply", response)
            sync_state_to_db()  # 同步状态
            st.rerun()
    else:
        st.info("👉 请在右侧主窗口进行全屏沉浸式阅读与对话。")

# ==========================================
# 6. 页面路由实现
# ==========================================

# ----------------- 全屏 AI 学伴模式 -----------------
if st.session_state.chat_fullscreen:
    st.header("💬 智创 AI 学伴 (全屏沉浸模式)")
    st.caption("在此模式下，您可以更舒适地阅读大段长文或查看详细代码结构。点击侧边栏的“退出全屏对话”即可返回工作台。")

    chat_container_full = st.container(height=650)
    with chat_container_full:
        for msg in st.session_state.chat_history:
            with st.chat_message(msg["role"]):
                st.write(msg["content"])

    prompt_full = st.chat_input("在全屏模式下向学伴提问...")
    if prompt_full:
        st.session_state.chat_rounds += 1
        st.session_state.chat_history.append({"role": "user", "content": prompt_full})
        insert_log("User Chat", prompt_full)
        sync_state_to_db()  # 同步状态

        with chat_container_full:
            with st.chat_message("user"): st.write(prompt_full)
            with st.chat_message("assistant"):
                with st.spinner("思考中..."):
                    response = get_ai_response(prompt_full)
                    st.write(response)

        st.session_state.chat_history.append({"role": "assistant", "content": response})
        insert_log("AI Reply", response)
        sync_state_to_db()  # 同步状态
        st.rerun()

# ----------------- 教师专属：账号管理 -----------------
elif page_selection == "👥 账号管理" and st.session_state.role == "admin":
    st.header("👥 学生账号管理与批量导入")
    st.info("在此页面您可以单独创建账号，或通过上传 CSV 模板文件批量导入学生信息。")

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("➕ 创建单个账号")
        with st.form("create_user_form"):
            new_user = st.text_input("登录用户名")
            new_pwd = st.text_input("登录密码")
            submit_create = st.form_submit_button("创建账号")
            if submit_create:
                if not new_user or not new_pwd:
                    st.warning("用户名和密码不能为空！")
                else:
                    try:
                        conn = sqlite3.connect(DB_FILE)
                        c = conn.cursor()
                        c.execute("INSERT INTO users (username, password, role) VALUES (?, ?, 'student')",
                                  (new_user, new_pwd))
                        conn.commit()
                        conn.close()
                        st.success(f"学生账号 {new_user} 创建成功！")
                    except sqlite3.IntegrityError:
                        st.error(f"用户名 {new_user} 已存在，请更换！")

    with col2:
        st.subheader("📂 批量导入账号 (CSV)")
        st.markdown("CSV 文件必须包含表头: `username`, `password`")
        uploaded_csv = st.file_uploader("上传 CSV 格式表格", type=["csv"])
        if uploaded_csv:
            try:
                df_users = pd.read_csv(uploaded_csv)
                st.dataframe(df_users.head(3))
                if 'username' in df_users.columns and 'password' in df_users.columns:
                    if st.button("开始批量导入", type="primary"):
                        conn = sqlite3.connect(DB_FILE)
                        c = conn.cursor()
                        success_count = 0
                        for index, row in df_users.iterrows():
                            try:
                                c.execute("INSERT INTO users (username, password, role) VALUES (?, ?, 'student')",
                                          (str(row['username']), str(row['password'])))
                                success_count += 1
                            except sqlite3.IntegrityError:
                                pass  # 忽略重复用户名
                        conn.commit()
                        conn.close()
                        st.success(f"成功导入 {success_count} 个新账号！（跳过已存在的账号）")
                else:
                    st.error("CSV 文件缺少必要的 'username' 或 'password' 列。")
            except Exception as e:
                st.error(f"读取文件失败: {e}")

# ----------------- 教师专属：全景概览 -----------------
elif page_selection == "👀 教师数据看板" and st.session_state.role == "admin":
    st.header("👨‍🏫 教师驾驶舱：学生情况全景概览")
    df_logs = get_all_logs()

    # 提取学生列表 (过滤掉 admin 的操作)
    students = \
    df_logs[df_logs['action_type'].str.contains(r'\[stu.*\]', na=False)]['action_type'].str.extract(r'\[(.*?)\]')[
        0].unique()
    st.metric("已活跃平台学生数", len(students))

    st.subheader("学生操作流水")
    selected_stu = st.selectbox("选择学生查看详细日志", ["所有学生"] + list(students))
    if selected_stu != "所有学生":
        filtered_df = df_logs[df_logs['action_type'].str.startswith(f"[{selected_stu}]")]
    else:
        filtered_df = df_logs[df_logs['action_type'].str.contains(r'\[stu.*\]', na=False)]
    st.dataframe(filtered_df, use_container_width=True)

# ----------------- 页面一：AI 草图诊断 -----------------
elif page_selection == "1. AI 草图诊断":
    st.header("📐 阶段一：AI 草图初步诊断")
    uploaded_img = st.file_uploader("请上传台灯正等轴测图（支持 jpg/png）", type=["jpg", "jpeg", "png"])

    if uploaded_img is not None:
        col1, col2 = st.columns([1, 1])
        with col1:
            st.image(uploaded_img, caption="学生草图原件", use_container_width=True)

        with col2:
            if st.button("开始 AI 图像诊断", type="primary"):
                insert_log("Sketch Upload", uploaded_img.name)
                with st.spinner("AI 正在解析设计语言..."):
                    vision_prompt = """
                    请分析这张产品的设计草图。
                    【核心评价原则】：作为鼓励创新的导师，请您对设计的新颖性进行严格且有区分度的评价！
                    1. 严控常规形态：如果草图呈现出的是**常见的、传统的台灯形态**（如：普通的折叠悬臂灯、传统的圆柱底座加圆锥灯罩等市面上泛滥的造型），请认定其缺乏创新，必须给予**较低的新颖性评分（建议50分以下）**，并在形态原创度上打低分。
                    2. 鼓励跨界创新：如果草图呈现出非传统、跨界的造型（例如：融入了中国古典建筑如塔楼/天坛形态、动植物仿生设计、或奇幻风格等），请认定其具备极高的“形态原创度”，并给予很高的新颖性评分（建议85分以上）。

                    请严格输出为合法的 JSON 格式（不要包含额外的markdown代码块标记）。
                    【注意】：所有的键名和字符串值必须使用英文双引号 (") 包裹，严禁使用中文引号（“”）或中文冒号（：）！
                    必须包含以下字段：
                    1. novelty_score: 新颖评分(0-100的整数，根据上述【核心评价原则】严格打分)
                    2. feasibility_score: 可行性评分(0-100的整数)
                    3. novelty_reason: 新颖性评语(10字内，精准提炼亮点或平庸点，如"形态过于常规"或"巧妙融合古建形态")
                    4. feasibility_reason: 可行性评语(10字内)
                    5. radar_data: 包含"形态原创度" (需与新颖评分逻辑一致), "结构合理度", "重心稳定性", "材料适配预估"的评分对象(0-100的整数)
                    6. analysis: 从"设计语言"(详细指出其形态属于常规还是跨界创新)和"基本物理约束"两个角度进行详细诊断。
                    """
                    base64_str = base64.b64encode(uploaded_img.getvalue()).decode('utf-8')
                    raw_result = get_ai_response(prompt_text=vision_prompt, base64_image=base64_str)

                    try:
                        ai_data = extract_json_from_text(raw_result)
                        st.session_state.student_data["sketch_uploaded"] = True
                        st.session_state.student_data["sketch_scores"] = ai_data
                        insert_log("Sketch Eval", json.dumps(ai_data, ensure_ascii=False))
                        sync_state_to_db()  # 同步状态

                        m1, m2 = st.columns(2)
                        m1.metric("新颖性", f"{ai_data['novelty_score']}", ai_data['novelty_reason'])
                        m2.metric("可行性", f"{ai_data['feasibility_score']}", ai_data['feasibility_reason'])

                        radar_values = ai_data['radar_data']
                        df_radar = pd.DataFrame({
                            'r': [radar_values['形态原创度'], radar_values['结构合理度'], radar_values['重心稳定性'],
                                  radar_values['材料适配预估']],
                            'theta': ['形态原创度', '结构合理度', '重心稳定性', '材料适配预估']
                        })
                        fig_radar = px.line_polar(df_radar, r='r', theta='theta', line_close=True)
                        st.plotly_chart(fig_radar, use_container_width=True)

                        st.markdown("### 🤖 诊断意见\n" + str(ai_data.get('analysis', '')))
                    except Exception as e:
                        st.error("解析失败，请重试。")

# ----------------- 页面二：3D 虚拟仿真 (交互组装 + 受力图) -----------------
elif page_selection == "2. 3D 虚拟仿真与测试":
    st.header("⚙️ 阶段二：3D 虚拟仿真与受力计算 (可交互式组装)")

    col_mat, col_view = st.columns([1, 2])
    with col_mat:
        material_density = {"PLA - 1.24 g/cm³": 1.24, "ABS - 1.04 g/cm³": 1.04}
        density = material_density[st.selectbox("打印材料", list(material_density.keys()))]
        # 当处于组装完成状态时才显示受力预估选项
        if st.session_state.assembly_confirmed:
            view_mode = st.radio("3D 可视化模式", ["普通实体组合模式", "受力应力预估分布 (Pseudo-FEA)"])
        else:
            view_mode = "普通实体组合模式"

    uploaded_stls = st.file_uploader("请上传台灯的所有零件 .stl 文件（可多选）", type=["stl"], accept_multiple_files=True)

    if uploaded_stls:
        # 1. 状态初始化：为每个上传的文件分配初始目标坐标点 (默认 0,0,0)
        current_names = [f.name for f in uploaded_stls]
        for name in current_names:
            if name not in st.session_state.part_offsets:
                st.session_state.part_offsets[name] = [0.0, 0.0, 0.0]

        # 2. 如果已经组装完成，允许点击按钮回退到组装模式
        if st.session_state.assembly_confirmed:
            st.success("🎉 零件已成功合并为整体！您可以随时修改装配位置。")
            if st.button("🔧 重新调整组装位置"):
                st.session_state.assembly_confirmed = False
                st.rerun()

        # 3. 正在组装模式：显示绝对坐标控制台和渲染画面
        if not st.session_state.assembly_confirmed:
            st.warning(
                "进入工程组装模式：请为各零件输入底部中心点的绝对坐标以进行装配。提示：可点击右侧图表右上角【⛶ 全屏】以大视图查看！")

            col_controls, col_render = st.columns([1, 2.5])
            meshes_for_view = []

            with col_controls:
                st.subheader("🛠️ 绝对坐标装配台")
                for stl in uploaded_stls:
                    with st.expander(f"📍 {stl.name}", expanded=True):
                        st.caption("设置该零件底部中心点的目标绝对坐标 (mm)")
                        col_x, col_y, col_z = st.columns(3)
                        with col_x:
                            tx = st.number_input("X 坐标", value=st.session_state.part_offsets[stl.name][0], step=1.0,
                                                 key=f"x_{stl.name}")
                        with col_y:
                            ty = st.number_input("Y 坐标", value=st.session_state.part_offsets[stl.name][1], step=1.0,
                                                 key=f"y_{stl.name}")
                        with col_z:
                            tz = st.number_input("Z 坐标", value=st.session_state.part_offsets[stl.name][2], step=1.0,
                                                 key=f"z_{stl.name}")
                        st.session_state.part_offsets[stl.name] = [tx, ty, tz]

                    # 加载模型并计算其原始的底部中心点
                    mesh = trimesh.load(stl, file_type='stl')
                    min_b, max_b = mesh.bounds
                    bottom_center_x = (min_b[0] + max_b[0]) / 2.0
                    bottom_center_y = (min_b[1] + max_b[1]) / 2.0
                    bottom_center_z = min_b[2]

                    # 应用精准平移：先将原始底部中心移动到 0,0,0，再移动到用户输入的目标绝对坐标
                    translation_vector = [
                        tx - bottom_center_x,
                        ty - bottom_center_y,
                        tz - bottom_center_z
                    ]
                    mesh.apply_translation(translation_vector)
                    meshes_for_view.append(mesh)

                st.markdown("---")
                if st.button("✅ 确认组装无误，生成整体", type="primary", use_container_width=True):
                    st.session_state.assembly_confirmed = True
                    st.rerun()

            with col_render:
                fig_3d = go.Figure()
                colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b', '#e377c2', '#7f7f7f',
                          '#bcbd22', '#17becf']
                for idx, mesh in enumerate(meshes_for_view):
                    cx, cy, cz = mesh.vertices.T
                    ci, cj, ck = mesh.faces.T
                    fig_3d.add_trace(
                        go.Mesh3d(x=cx, y=cy, z=cz, i=ci, j=cj, k=ck, color=colors[idx % len(colors)], opacity=0.9,
                                  name=uploaded_stls[idx].name))
                fig_3d.update_layout(scene=dict(aspectmode='data'), height=650, margin=dict(l=0, r=0, b=0, t=0))
                st.plotly_chart(fig_3d, use_container_width=True)

        # 4. 已确认组装模式：融合网格、受力分析和物理计算
        else:
            meshes = []
            for stl in uploaded_stls:
                mesh = trimesh.load(stl, file_type='stl')

                # 在物理计算前，同样执行底部中心绝对坐标对齐
                min_b, max_b = mesh.bounds
                bc_x = (min_b[0] + max_b[0]) / 2.0
                bc_y = (min_b[1] + max_b[1]) / 2.0
                bc_z = min_b[2]
                tx, ty, tz = st.session_state.part_offsets[stl.name]

                mesh.apply_translation([tx - bc_x, ty - bc_y, tz - bc_z])
                meshes.append(mesh)

            with st.spinner("正在将几何体融合为一个无缝整体..."):
                if len(meshes) > 1:
                    combined_mesh = trimesh.util.concatenate(meshes)
                else:
                    combined_mesh = meshes[0]

                volume = combined_mesh.volume / 1000
                area = combined_mesh.area / 100
                mass = volume * density
                center_mass = combined_mesh.center_mass
                bounds = combined_mesh.bounds

                col_data, col_3d = st.columns([1, 2])

                with col_data:
                    st.subheader(f"📊 整体物理属性")
                    st.metric("总真实体积 (cm³)", f"{volume:.2f}")
                    st.metric("总表面积 (cm²)", f"{area:.2f}")
                    st.metric("总预估质量 (g)", f"{mass:.2f}")
                    st.code(
                        f"系统质心坐标(mm):\nX: {center_mass[0]:.2f}\nY: {center_mass[1]:.2f}\nZ: {center_mass[2]:.2f}")

                with col_3d:
                    x, y, z = combined_mesh.vertices.T
                    i, j, k = combined_mesh.faces.T

                    fig_3d = go.Figure()
                    if view_mode == "受力应力预估分布 (Pseudo-FEA)":
                        st.caption(
                            "🔍 应力热力图模型：基于悬臂梁力学原理估算。红黄区为高应力区（截面积小或底部受弯大），蓝区为低应力区。")

                        # 动态重力/载荷滑块调整为最大5.0，步长0.2
                        load_factor = st.slider("⚖️ 调节顶部附加垂直载荷/重力倍数",
                                                min_value=1.0, max_value=5.0, value=1.0, step=0.2,
                                                help="拖动滑块模拟在模型顶部施加重物，观察应力高危区（红色）的动态蔓延。")

                        # 物理启发估算：修正的伪有限元模型 (符合材料力学规律)
                        # 1. 载荷累积：假定顶部受载或自重，越靠近底部固定端 (z越小)，累积弯矩越大 -> ∝ (z_max - z)
                        # 2. 截面响应：表面弯曲应力 σ = M*y/I，近似与半径的三次方成反比 -> ∝ 1/r^3
                        z_max = np.max(z)
                        z_min = np.min(z)
                        dx = x - center_mass[0]
                        dy = y - center_mass[1]
                        r_local = np.sqrt(dx ** 2 + dy ** 2)

                        # 限制最小安全半径，防止截面极小处出现除零或奇异值溢出
                        r_safe = np.clip(r_local, a_min=max(1.0, np.max(r_local) * 0.05), a_max=None)

                        # 计算基础应力指标
                        base_stress = ((z_max - z) + 0.05 * (z_max - z_min)) / (r_safe ** 2.5)

                        # 应用滑块的载荷系数
                        actual_stress = base_stress * load_factor

                        # 关键点：为了让滑块产生"红色蔓延"的动态视觉效果，需要固定最大颜色的映射阈值
                        # 设定基准状态下(载荷=1)的最大应力的2倍作为红色上限
                        ref_max_stress = np.max(base_stress)

                        fig_3d.add_trace(go.Mesh3d(
                            x=x, y=y, z=z, i=i, j=j, k=k,
                            intensity=actual_stress,
                            colorscale='Jet',
                            showscale=True,
                            cmin=0,  # 固定最低蓝色基准
                            cmax=ref_max_stress * 2.5,  # 固定最高红色基准
                            colorbar_title="应力强度"
                        ))
                    else:
                        fig_3d.add_trace(go.Mesh3d(x=x, y=y, z=z, i=i, j=j, k=k, color='lightgrey', opacity=0.8))

                    # 标记整体质心
                    fig_3d.add_trace(
                        go.Scatter3d(x=[center_mass[0]], y=[center_mass[1]], z=[center_mass[2]], mode='markers',
                                     marker=dict(color='red', size=8), name="系统质心"))
                    fig_3d.update_layout(scene=dict(aspectmode='data'), height=600, margin=dict(l=0, r=0, b=0, t=0))
                    st.plotly_chart(fig_3d, use_container_width=True)

                st.markdown("---")
                if st.button("生成力学仿真诊断报告", type="primary"):
                    insert_log("3D Simulation", f"组装完毕, 总重 {mass:.2f}g")
                    prompt_data = f"台灯整体质量 {mass:.2f} 克。重组合品质心空间坐标 [X:{center_mass[0]:.2f}, Y:{center_mass[1]:.2f}, Z:{center_mass[2]:.2f}]。整体垂直高度 {bounds[0][2]:.2f} 到 {bounds[1][2]:.2f}。请评估该最终组装体的平衡性、倾倒临界角风险以及各部件组装连接处是否容易应力断裂。"
                    with st.spinner("AI 正在解析重力网格拓扑与力学反馈..."):
                        report = get_ai_response(prompt_data)
                        st.session_state.student_data["simulation_done"] = True
                        st.session_state.student_data["simulation_data"] = report
                        insert_log("Simulation Report", report)
                        sync_state_to_db()  # 同步状态
                        st.warning("⚠️ **物理约束预警与优化方案**")
                        st.markdown(report)

# ----------------- 页面三：双轨终结性评价 -----------------
elif page_selection == "3. 多维学情评价看板":
    st.header("📈 阶段三：双轨制最终综合评价")
    st.info("AI 将综合您的前置探究过程，并结合您上传的最终实物成品照片，分别给出过程分与实物分。")

    physical_img = st.file_uploader("📸 请上传最终 3D 打印物化成品的照片/视频截图", type=["jpg", "jpeg", "png"])

    if physical_img and st.button("🔄 生成最终双轨评价", type="primary"):
        history_context = f"""
        学生探究轨迹数据：
        1. 提问探究：{st.session_state.chat_rounds} 轮。
        2. 草图评价：{st.session_state.student_data.get('sketch_scores', '无')}。
        3. 3D仿真是否完成：{'是' if st.session_state.student_data['simulation_done'] else '否'}。

        结合上传的最终成品照片外观，请进行“双轨评价”。
        必须输出严格的 JSON 格式（无markdown），键名使用英文双引号：
        1. "process_score": 探究过程得分(0-100)
        2. "product_score": 实物成品得分(0-100)
        3. "radar": 含:"探究积极性", "结构优化度", "实物还原度", "外观表面质量", "综合工程素养" 的评分(0-100)
        4. "summary": 给该同学的一段导师寄语。
        """

        with st.spinner("AI 正在图文并茂地评估您的探究全过程与实物..."):
            base64_img = base64.b64encode(physical_img.getvalue()).decode('utf-8')
            raw_eval = get_ai_response(history_context, base64_img)

            try:
                eval_data = extract_json_from_text(raw_eval)
                insert_log("Final Evaluation", json.dumps(eval_data, ensure_ascii=False))

                col_profile, col_class = st.columns([1, 1.2])
                with col_profile:
                    st.subheader("🧑‍🎓 AI 综合能力雷达")
                    radar_d = eval_data['radar']
                    df_eval = pd.DataFrame({
                        'r': [radar_d['探究积极性'], radar_d['结构优化度'], radar_d['实物还原度'],
                              radar_d['外观表面质量'], radar_d['综合工程素养']],
                        'theta': ['探究积极性', '结构优化度', '实物还原度', '外观表面质量', '综合工程素养']
                    })
                    fig_eval = px.line_polar(df_eval, r='r', theta='theta', line_close=True)
                    fig_eval.update_traces(fill='toself', line_color='#10B981')
                    st.plotly_chart(fig_eval, use_container_width=True)

                with col_class:
                    m1, m2 = st.columns(2)
                    m1.metric("🛠️ 过程性探究得分", f"{eval_data['process_score']} 分")
                    m2.metric("🏆 终结性实物得分", f"{eval_data['product_score']} 分")

                    st.markdown("---")
                    st.subheader("📝 导师寄语")
                    st.info(eval_data['summary'])

            except Exception as e:
                st.error("评价数据解析失败。")
                st.code(raw_eval)

# ----------------- 教师专属：数据库管理 -----------------
elif page_selection == "🗄️ 数据库后台管理" and st.session_state.role == "admin":
    st.header("🗄️ 数据库操作看板 (CRUD)")
    df_logs = get_all_logs()
    st.dataframe(df_logs, use_container_width=True)

    st.markdown("---")
    if st.button("⚠️ 清空所有日志数据", type="secondary"):
        clear_all_logs()
        st.success("已清空")
        st.rerun()