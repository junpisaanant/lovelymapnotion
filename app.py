import streamlit as st
import requests
import base64
import folium
from streamlit_folium import st_folium
from folium.features import DivIcon
import re
import pandas as pd

# --- CONFIGURATION ---
try:
    CLIENT_ID = st.secrets["CLIENT_ID"]
    CLIENT_SECRET = st.secrets.get("CLIENT_SECRET", "")
except:
    CLIENT_ID = "YOUR_CLIENT_ID"
    CLIENT_SECRET = "YOUR_CLIENT_SECRET"

REDIRECT_URI = "http://localhost:8501" 
AUTH_URL = f"https://api.notion.com/v1/oauth/authorize?owner=user&client_id={CLIENT_ID}&redirect_uri={REDIRECT_URI}&response_type=code"

st.set_page_config(page_title="Notion Map: V14 Color & Export", layout="wide", page_icon="🎨")

# --- INITIALIZE SESSION STATE ---
if 'search_results' not in st.session_state:
    st.session_state['search_results'] = None

# --- HELPER FUNCTIONS ---
def parse_prop_to_string(prop):
    try:
        p_type = prop["type"]
        if p_type == "title": return prop["title"][0]["plain_text"] if prop["title"] else ""
        elif p_type == "rich_text": return prop["rich_text"][0]["plain_text"] if prop["rich_text"] else ""
        elif p_type == "url": return prop["url"] if prop["url"] else ""
        elif p_type == "select": return prop["select"]["name"] if prop["select"] else ""
        elif p_type == "multi_select": return ", ".join([m["name"] for m in prop["multi_select"]])
        elif p_type == "date": return prop["date"]["start"] if prop["date"] else ""
        elif p_type == "number": return str(prop["number"])
        return ""
    except: return ""

def extract_lat_lon(data_str):
    if not data_str or not isinstance(data_str, str): return None, None
    if "goo.gl" in data_str or "bit.ly" in data_str or "youtu.be" in data_str:
        try:
            headers = {'User-Agent': 'Mozilla/5.0'}
            resp = requests.get(data_str, allow_redirects=True, timeout=5, headers=headers)
            data_str = resp.url 
        except: pass

    patterns = [
        r'@(-?\d+\.\d+),(-?\d+\.\d+)', 
        r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)', 
        r'(?:q|search|loc)/(-?\d+\.\d+),(-?\d+\.\d+)', 
        r'(-?\d{1,3}\.\d+)[,\s]+(-?\d{1,3}\.\d+)' 
    ]
    for p in patterns:
        match = re.search(p, data_str)
        if match:
            lat, lon = float(match.group(1)), float(match.group(2))
            if -90 <= lat <= 90: return lat, lon
    return None, None

def extract_uuid(url):
    match = re.search(r'([a-f0-9]{32})', url)
    if match: return match.group(1)
    return None

def get_database_schema(db_id, token):
    url = f"https://api.notion.com/v1/databases/{db_id}"
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"}
    response = requests.get(url, headers=headers)
    if response.status_code == 200: return response.json()
    return None

@st.cache_data(ttl=300) 
def get_relation_options(related_db_id, token):
    url = f"https://api.notion.com/v1/databases/{related_db_id}/query"
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}
    payload = {"page_size": 100} 
    response = requests.post(url, headers=headers, json=payload)
    options = {} 
    if response.status_code == 200:
        results = response.json().get("results", [])
        for page in results:
            title_text = "Untitled"
            for prop_name, prop_val in page["properties"].items():
                if prop_val["type"] == "title":
                    if prop_val["title"]: title_text = prop_val["title"][0]["plain_text"]
                    break
            options[title_text] = page["id"]
    return options

def query_database_with_filter(db_id, token, filter_payload=None, max_rows=0):
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}
    all_results = []
    has_more = True
    next_cursor = None
    while has_more:
        payload = {"page_size": 100}
        if filter_payload: payload["filter"] = filter_payload
        if next_cursor: payload["start_cursor"] = next_cursor   
        response = requests.post(url, headers=headers, json=payload)
        if response.status_code == 200:
            data = response.json()
            results = data.get("results", [])
            all_results.extend(results)
            next_cursor = data.get("next_cursor")
            has_more = data.get("has_more")
            if max_rows > 0 and len(all_results) >= max_rows:
                all_results = all_results[:max_rows]
                break
        else: break
    return all_results

# --- UI START ---
st.title("🎨 Notion Map: Export & Color")

# AUTH
if "code" in st.query_params and not st.session_state.get('access_token'):
    code = st.query_params["code"]
    auth_creds = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    try:
        res = requests.post("https://api.notion.com/v1/oauth/token", headers={"Authorization": f"Basic {auth_creds}", "Content-Type": "application/json"}, json={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI})
        if res.status_code == 200:
            st.session_state.access_token = res.json()["access_token"]
            st.query_params.clear()
            st.rerun()
    except: pass

if 'access_token' not in st.session_state:
    st.info("กรุณา Login ก่อน")
    st.markdown(f'<a href="{AUTH_URL}" target="_self"><button style="background-color:#E16259;color:white;border:none;padding:10px 20px;border-radius:5px;cursor:pointer;">Login with Notion</button></a>', unsafe_allow_html=True)
else:
    # STEP 1: LINK
    with st.expander("🔗 เชื่อมต่อ Database", expanded=True):
        c1, c2 = st.columns([4, 1])
        with c1: db_url = st.text_input("ลิงก์ Notion Database:", key="db_url_v14")
        with c2:
            st.write("")
            st.write("")
            if st.button("🔄 รีเซ็ต"):
                if 'db_schema' in st.session_state: del st.session_state['db_schema']
                if 'current_db_id' in st.session_state: del st.session_state['current_db_id']
                if 'search_results' in st.session_state: st.session_state['search_results'] = None
                st.rerun()
        
        if db_url:
            db_id = extract_uuid(db_url)
            if db_id:
                if 'current_db_id' not in st.session_state or st.session_state['current_db_id'] != db_id:
                    with st.spinner("กำลังอ่านหัวตาราง..."):
                        schema = get_database_schema(db_id, st.session_state.access_token)
                        if schema:
                            st.session_state['db_schema'] = schema['properties']
                            st.session_state['current_db_id'] = db_id
                        else: st.error("อ่านตารางไม่ได้ (เช็คสิทธิ์การเข้าถึง)")
    
    # STEP 2: MULTI-FILTER
    if 'db_schema' in st.session_state:
        props = st.session_state['db_schema']
        
        st.write("---")
        st.subheader("🔍 ตั้งค่าตัวกรอง")
        
        filterable_props = {k: v for k, v in props.items() if v['type'] in ['select', 'multi_select', 'status', 'checkbox', 'relation']}
        selected_filters = st.multiselect("เลือกคอลัมน์ที่ต้องการกรอง:", list(filterable_props.keys()))
        
        filter_conditions = []
        filter_descriptions = []
        
        if selected_filters:
            st.write("ระบุเงื่อนไข:")
            for col in selected_filters:
                prop_info = filterable_props[col]
                p_type = prop_info['type']
                with st.container():
                    c_label, c_input = st.columns([1, 3])
                    c_label.markdown(f"**{col}**")
                    key_id = f"filter_input_{col}"
                    
                    if p_type in ['select', 'status']:
                        options = [opt['name'] for opt in prop_info[p_type]['options']]
                        val = c_input.selectbox(f"เลือกค่า:", options, key=key_id, label_visibility="collapsed")
                        if val:
                            filter_conditions.append({"property": col, p_type: {"equals": val}})
                            filter_descriptions.append(f"{col}={val}")
                    elif p_type == 'multi_select':
                        options = [opt['name'] for opt in prop_info['multi_select']['options']]
                        val = c_input.selectbox(f"เลือกค่า:", options, key=key_id, label_visibility="collapsed")
                        if val:
                            filter_conditions.append({"property": col, "multi_select": {"contains": val}})
                            filter_descriptions.append(f"{col} มี {val}")
                    elif p_type == 'checkbox':
                        val = c_input.radio(f"สถานะ:", [True, False], key=key_id, horizontal=True)
                        filter_conditions.append({"property": col, "checkbox": {"equals": val}})
                        filter_descriptions.append(f"{col} is {val}")
                    elif p_type == 'relation':
                        related_db_id = prop_info['relation']['database_id']
                        if related_db_id:
                            relation_opts = get_relation_options(related_db_id, st.session_state.access_token)
                            if relation_opts:
                                selected_name = c_input.selectbox(f"เลือก:", list(relation_opts.keys()), key=key_id, label_visibility="collapsed")
                                if selected_name:
                                    selected_id = relation_opts[selected_name]
                                    filter_conditions.append({"property": col, "relation": {"contains": selected_id}})
                                    filter_descriptions.append(f"{col} -> {selected_name}")

        final_payload = None
        if len(filter_conditions) == 1: final_payload = filter_conditions[0]
        elif len(filter_conditions) > 1: final_payload = {"and": filter_conditions}
        desc_text = " + ".join(filter_descriptions) if filter_descriptions else "ทั้งหมด"

        # STEP 3: SETTINGS
        st.write("---")
        
        data_limit_option = st.radio("จำนวนข้อมูลที่จะดึง:", ["100 รายการแรก", "กำหนดเอง", "ทั้งหมด"], horizontal=True)
        max_rows = 100
        if data_limit_option == "กำหนดเอง": max_rows = st.number_input("ระบุจำนวน:", 1, 5000, 500)
        elif data_limit_option == "ทั้งหมด": max_rows = 0
        
        all_cols_list = list(props.keys())
        idx_geo, idx_label = 0, 0
        for i, c in enumerate(all_cols_list):
            if props[c]['type'] == 'title': idx_label = i 
            if any(x in c for x in ["Map", "Link", "พิกัด", "Location", "URL"]): idx_geo = i 
        
        c_fetch, c_cols = st.columns([1, 2])
        
        with c_cols:
            st.caption("ตั้งค่าการแสดงผล:")
            c_r1_1, c_r1_2 = st.columns(2)
            c_r2_1, c_r2_2 = st.columns(2)
            
            with c_r1_1: col_geo = st.selectbox("📍 คอลัมน์พิกัด/Link", all_cols_list, index=idx_geo)
            with c_r1_2: col_label = st.selectbox("🏷️ คอลัมน์ชื่อสถานที่", all_cols_list, index=idx_label)
            
            with c_r2_1:
                date_cols = [k for k, v in props.items() if v['type'] == 'date']
                col_date = st.selectbox("📅 คอลัมน์วันที่ (ถ้ามี)", ["-- ไม่ระบุ --"] + date_cols)
            
            with c_r2_2:
                map_style = st.selectbox("🎨 รูปแบบแผนที่", 
                                         ["CartoDB voyager", "OpenStreetMap", "CartoDB positron", "CartoDB dark_matter"],
                                         index=0)
        
        with c_fetch:
            st.write("") 
            st.write("") 
            if st.button(f"🚀 ดึงข้อมูล ({desc_text})", type="primary"):
                st.session_state['search_results'] = None
                with st.spinner("กำลังดึงข้อมูล..."):
                    results = query_database_with_filter(
                        st.session_state['current_db_id'], 
                        st.session_state.access_token, 
                        final_payload,
                        max_rows
                    )
                    st.session_state['search_results'] = results
                    st.rerun()

        # ส่วนแสดงผล (Render Map & Export)
        if st.session_state.get('search_results') is not None:
            results = st.session_state['search_results']
            
            if results:
                st.success(f"พบข้อมูล {len(results)} รายการ")
                map_data = []
                for row in results:
                    p = row['properties']
                    icon = "📍"
                    if row.get("icon") and row["icon"]["type"] == "emoji": icon = row["icon"]["emoji"]
                    
                    raw_geo_obj = p.get(col_geo, {})
                    raw_geo_str = parse_prop_to_string(raw_geo_obj)
                    lat, lon = extract_lat_lon(raw_geo_str)
                    
                    label = parse_prop_to_string(p.get(col_label, {})) or "Unknown"
                    date_str = parse_prop_to_string(p.get(col_date, {})) if col_date != "-- ไม่ระบุ --" else "Unknown Date"
                    
                    if lat and lon:
                        map_data.append({"lat": lat, "lon": lon, "label": label, "icon": icon, "url": raw_geo_str, "date": date_str})
                
                if map_data:
                    df = pd.DataFrame(map_data)
                    st.info(f"📍 แสดงผล {len(df)} จุดบนแผนที่")

                    # --- COLOR LOGIC (เพิ่มใหม่!) ---
                    # 1. เรียงวันที่ และกำหนดสี
                    unique_dates = sorted(df['date'].unique())
                    # สี Palette สวยๆ (Hex code)
                    colors = ['#E63946', '#1D3557', '#F4A261', '#2A9D8F', '#E9C46A', '#F72585', '#7209B7', '#4361EE', '#4CC9F0', '#F3722C', '#90BE6D']
                    date_to_color = {d: colors[i % len(colors)] for i, d in enumerate(unique_dates)}
                    
                    # แสดง Legend สี (ให้ user รู้ว่าสีไหนคือวันไหน)
                    st.write("🎨 **ความหมายของสี:**")
                    cols = st.columns(len(unique_dates) if len(unique_dates) < 6 else 6)
                    for i, (d, c) in enumerate(date_to_color.items()):
                        with cols[i % 6]:
                            st.markdown(f"<span style='color:{c}; font-size:20px;'>●</span> {d}", unsafe_allow_html=True)
                    
                    m = folium.Map(location=[df.lat.mean(), df.lon.mean()], zoom_start=11, tiles=map_style)
                    
                    for _, r in df.iterrows():
                        marker_color = date_to_color[r['date']]
                        
                        date_html = f"<br><small style='color:{marker_color}'>📅 {r['date']}</small>"
                        html = f"""<div style="text-align:center;">
                        <div style="font-size:24px;">{r['icon']}</div>
                        <b>{r['label']}</b>{date_html}<br>
                        <a href="{r['url']}" target="_blank">Google Maps</a></div>"""
                        
                        # ใช้สีที่กำหนดใน Border ของ Icon
                        icon_html = f"""<div style="font-size:20px; background:white; border:3px solid {marker_color}; border-radius:50%; width:34px; height:34px; display:flex; align-items:center; justify-content:center;">{r['icon']}</div>"""
                        
                        folium.Marker(
                            [r['lat'], r['lon']], 
                            popup=html, 
                            tooltip=f"{r['label']} ({r['date']})", 
                            icon=DivIcon(html=icon_html)
                        ).add_to(m)
                    
                    st_folium(m, width=1000, height=500, returned_objects=[])

                    # --- EXPORT SECTION (เพิ่มใหม่!) ---
                    st.write("---")
                    st.subheader("📤 ส่งออกแผนที่ (Embed)")
                    c_export1, c_export2 = st.columns([1, 2])
                    
                    with c_export1:
                        # สร้างปุ่ม Download
                        map_html = m.get_root().render()
                        st.download_button(
                            label="📥 ดาวน์โหลดไฟล์ HTML",
                            data=map_html,
                            file_name="my_trip_map.html",
                            mime="text/html",
                            help="กดเพื่อโหลดไฟล์แผนที่ไปเปิดในเว็บอื่น"
                        )
                    
                    with c_export2:
                        st.info("""
                        **วิธีนำไปทำ Embed:**
                        1. ดาวน์โหลดไฟล์ `.html` ด้านซ้ายมือ
                        2. อัปโหลดไฟล์ขึ้นเว็บ Hosting (เช่น GitHub Pages, Google Drive, หรือ Hosting ของคุณ)
                        3. นำลิงก์มาใส่ใน iFrame:
                        `<iframe src="YOUR_LINK.html" width="100%" height="500"></iframe>`
                        """)

                else:
                    st.warning(f"พบ {len(results)} รายการ แต่ไม่มีรายการไหนมีพิกัดที่อ่านได้เลย")
            else:
                st.warning("ไม่พบข้อมูลตามเงื่อนไข")