import streamlit as st
import pandas as pd
import json
import functools
import httpx
from datetime import datetime, timedelta, date
from streamlit_calendar import calendar
from supabase import create_client

# --- 設定読み込み ---
USERS = json.loads(st.secrets["USERS"])
supabase = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])

def _db_guard(func):
    """Supabase に接続できないとき、生のトレースバックではなく案内を表示する。

    httpx.TransportError は「サーバーと通信できなかった」系の基底クラス。
    無料プランのプロジェクトが自動 pause されるとここに落ちる。
    クエリ内容の誤りなど他のエラーはそのまま送出して握り潰さない。
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except httpx.TransportError:
            st.error(
                "🔌 データベース（Supabase）に接続できませんでした。\n\n"
                "Supabase のプロジェクトが一時停止している可能性があります。"
                "管理者は Supabase ダッシュボードで **Restore project** を実行してください。"
            )
            st.stop()
    return wrapper

@_db_guard
def load_data():
    response = supabase.table("reservations").select("*").order("start_datetime").execute()
    if response.data:
        return pd.DataFrame(response.data)
    return pd.DataFrame(columns=["id", "nickname", "equipment", "start_datetime", "end_datetime", "notes"])

@_db_guard
def insert_reservation(nickname, equipment, start_dt, end_dt, notes=""):
    supabase.table("reservations").insert({
        "nickname": nickname,
        "equipment": equipment,
        "start_datetime": str(start_dt),
        "end_datetime": str(end_dt),
        "notes": notes if notes and notes.strip() else " "
    }).execute()

@_db_guard
def update_reservation(reservation_id, nickname, equipment, start_dt, end_dt, notes=""):
    supabase.table("reservations").update({
        "nickname": nickname,
        "equipment": equipment,
        "start_datetime": str(start_dt),
        "end_datetime": str(end_dt),
        "notes": notes if notes and notes.strip() else " "
    }).eq("id", reservation_id).execute()

@_db_guard
def delete_reservation(reservation_id):
    supabase.table("reservations").delete().eq("id", reservation_id).execute()

@_db_guard
def check_conflict(equipment, start_dt, end_dt, exclude_id=None):
    response = supabase.table("reservations").select("*").eq("equipment", equipment).execute()
    for r in response.data:
        if exclude_id and r["id"] == exclude_id:
            continue
        if r["start_datetime"] < str(end_dt) and r["end_datetime"] > str(start_dt):
            return True
    return False

def reservations_to_csv(df):
    """全予約を CSV（Excel でそのまま開けるよう BOM 付き UTF-8）にする。"""
    out = pd.DataFrame({
        "ID": df["id"],
        "利用者": df["nickname"],
        "機器": df["equipment"],
        "開始": pd.to_datetime(df["start_datetime"]).dt.strftime("%Y-%m-%d %H:%M"),
        "終了": pd.to_datetime(df["end_datetime"]).dt.strftime("%Y-%m-%d %H:%M"),
        # 備考なしの予約は DB に半角スペース1つで入っている
        "備考": df["notes"].fillna("").astype(str).str.strip(),
    })
    return out.to_csv(index=False).encode("utf-8-sig")

def _combine_with_hour(d, hour):
    if hour == 24:
        return datetime.combine(d + timedelta(days=1), datetime.min.time())
    return datetime.combine(d, datetime.min.time().replace(hour=hour))

# 週・日表示で日中（9〜18時）の範囲が分かるよう、9時の上の線と17時の下の線を太くする。
# 時間行の線はすべて border-top で引かれている（border-bottom は 0）ので、
# 17時の下の線は 18時の行の border-top にあたる。
DAYTIME_LINES_CSS = """
.fc .fc-timegrid-slot[data-time="09:00:00"],
.fc .fc-timegrid-slot[data-time="18:00:00"] {
    border-top-width: 3px !important;
}
"""

# FullCalendar は週・日表示で予約ブロックの右に列幅 2.5% しか余白を残さない。
# 同じ時間帯に別の予約を入れるときはこの余白をクリックするので、広げておく。
# 横並びで細くなった予約は、マウスを乗せている間だけ手前に出して列幅いっぱいに広げる
# （横位置はインライン style で指定されているため !important が要る）。
CALENDAR_CSS = DAYTIME_LINES_CSS + """
.fc-direction-ltr .fc-timegrid-col-events {
    margin: 0 20% 0 2px !important;
}
.fc-timegrid-event-harness:hover {
    left: 0 !important;
    right: 0 !important;
    z-index: 10 !important;
}
"""

def _event_colors(df, equipment_colors):
    """予約ごとの色を決める。

    equipment_colors の値は色1つか、色のリスト（パレット）。パレットの機器は、
    時間が重なる予約どうしで違う色になるよう、開始の早い順に「重なっている予約が
    使っていない最初の色」を割り当てる。重ならない予約はパレットの先頭の色になる。
    ページを開き直しても同じ結果になるよう、乱数は使わない。
    """
    colors = {}
    for equipment, color in equipment_colors.items():
        rows = df[df["equipment"] == equipment]
        if not isinstance(color, list):
            colors.update({i: color for i in rows.index})
            continue
        starts = pd.to_datetime(rows["start_datetime"])
        ends = pd.to_datetime(rows["end_datetime"])
        order = sorted(rows.index, key=lambda i: (starts[i], -(ends[i] - starts[i]), rows.at[i, "id"]))
        active = []  # (終了時刻, 色番号)
        for n, i in enumerate(order):
            active = [(e, k) for e, k in active if e > starts[i]]
            used = {k for _, k in active}
            free = [k for k in range(len(color)) if k not in used]
            k = free[0] if free else n % len(color)
            active.append((ends[i], k))
            colors[i] = color[k]
    return colors

def show_calendar_page(title, equipment_colors, page_key, allow_overlap=False):
    equipment_list = list(equipment_colors.keys())
    st.caption("📌 空き時間をクリック → 新規予約　／　既存の予約をクリック → 詳細・修正・削除")
    if st.button("🏠 トップに戻る"):
        st.switch_page("Home.py")

    df_all = load_data()
    df = df_all[df_all["equipment"].isin(equipment_list)] if not df_all.empty else df_all

    events = []
    if not df.empty:
        row_colors = _event_colors(df, equipment_colors)
        for idx, row in df.iterrows():
            notes_val = str(row.get('notes', '')).strip()
            # 備考があればタイトルに追記
            if notes_val and notes_val != "nan":
                title_str = f"{row['nickname']} ({row['equipment']}) 📝{notes_val}"
            else:
                title_str = f"{row['nickname']} ({row['equipment']})"
            events.append({
                "id": str(row['id']),
                "title": title_str,
                "start": row['start_datetime'],
                "end": row['end_datetime'],
                "backgroundColor": row_colors.get(idx, "#808080"),
                "borderColor": row_colors.get(idx, "#808080")
            })

    calendar_options = {
    "headerToolbar": {
        "left": "today prev,next",
        "center": "title",
        "right": "dayGridMonth,timeGridWeek,timeGridDay",
    },
    "initialView": "timeGridWeek",
    "navLinks": True,
    "editable": False,
    "selectable": True,
    "selectMinDistance": 0,
    "slotEventOverlap": False,    # 同じ時間帯の予約を重ねず横に並べる
    "timeZone": "Asia/Tokyo",
    "slotLabelFormat": {"hour": "2-digit", "minute": "2-digit", "hour12": False},
    "eventTimeFormat": {"hour": "2-digit", "minute": "2-digit", "hour12": False},
    "slotDuration": "01:00:00",
    "slotLabelInterval": "01:00:00",
    "slotMinTime": "00:00:00",
    "slotMaxTime": "24:00:00",
    "scrollTime": "00:00:00",
    "expandRows": False,          # ← True から False に変更（month表示との干渉を防ぐ）
    "contentHeight": "auto",      # ← そのまま維持
    "dayMaxEvents": True,         # ← 追加：多すぎるイベントは"+N more"に折りたたむ
}

    cal_result = calendar(events=events, options=calendar_options,
                          custom_css=CALENDAR_CSS, key=page_key)

    slot_min_h = int(calendar_options["slotMinTime"][:2])
    slot_max_h = int(calendar_options["slotMaxTime"][:2])

    trigger = None
    init_start = None
    init_end = None

    if cal_result and cal_result.get("select"):
        selected = cal_result["select"]
        try:
            init_start = datetime.fromisoformat(selected.get("start", "")[:16])
            init_end = datetime.fromisoformat(selected.get("end", "")[:16])
        except Exception:
            init_start = datetime.now().replace(minute=0, second=0, microsecond=0)
            init_end = init_start + timedelta(hours=1)
        trigger = "new"

    elif cal_result and cal_result.get("dateClick"):
        try:
            raw = cal_result["dateClick"].get("date", "")
            is_all_day = cal_result["dateClick"].get("allDay", False)
            init_start = datetime.fromisoformat(raw[:16])
            if is_all_day:
                init_start = init_start.replace(hour=slot_min_h, minute=0, second=0)
                if slot_max_h >= 24:
                    extra_days = slot_max_h // 24
                    end_h = slot_max_h % 24
                    end_date = init_start.date() + timedelta(days=extra_days)
                    init_end = datetime.combine(end_date, datetime.min.time().replace(hour=end_h))
                else:
                    init_end = init_start.replace(hour=slot_max_h, minute=0, second=0)
            else:
                init_end = init_start + timedelta(hours=1)
        except Exception:
            init_start = datetime.now().replace(minute=0, second=0, microsecond=0)
            init_end = init_start + timedelta(hours=1)
        trigger = "new"

    if trigger == "new" and init_start and init_end:
        @st.dialog("🆕 新規予約")
        def show_new_reservation_dialog(init_start, init_end):
            st.markdown(f"選択時間：**{init_start.strftime('%Y-%m-%d %H:%M')}** 〜 **{init_end.strftime('%Y-%m-%d %H:%M')}**")

            user_options = ["名前を選択してください"] + USERS
            saved = st.session_state.get("lab_user", "")
            default_index = user_options.index(saved) if saved and saved in user_options else 0

            nickname = st.selectbox("利用者", user_options, index=default_index)
            equipment = st.selectbox("機器を選択", equipment_list)
            col1, col2 = st.columns(2)
            with col1:
                start_date = st.date_input("開始日", init_start.date())
                start_hour = st.selectbox(
                    "開始時間", list(range(25)), index=init_start.hour,
                    format_func=lambda h: f"{h:02d}:00"
                )
            with col2:
                end_date = st.date_input("終了日", init_end.date())
                end_hour = st.selectbox(
                    "終了時間", list(range(25)), index=min(init_end.hour, 24),
                    format_func=lambda h: f"{h:02d}:00"
                )
            notes = st.text_area("備考（任意）", placeholder="メモ", height=80)

            _, col_center, _ = st.columns([1, 2, 1])
            with col_center:
                if st.button("✅ 予約する", type="primary", use_container_width=True):
                    if nickname == "名前を選択してください":
                        st.error("利用者名を選択してください。")
                    else:
                        start_dt = _combine_with_hour(start_date, start_hour)
                        end_dt = _combine_with_hour(end_date, end_hour)
                        if start_dt >= end_dt:
                            st.error("終了日時は開始日時より後に設定してください。")
                        else:
                            if not allow_overlap and check_conflict(equipment, start_dt, end_dt):
                                st.error("⚠️ その時間は既に別の予約が入っています。")
                            else:
                                insert_reservation(nickname, equipment, start_dt, end_dt, notes)
                                st.session_state["lab_user"] = nickname
                                st.success("予約完了！")
                                st.rerun()
        show_new_reservation_dialog(init_start, init_end)

    if cal_result and cal_result.get("eventClick"):
        clicked_id = int(cal_result["eventClick"]["event"]["id"])
        df_reload = load_data()
        df_click = df_reload[df_reload["id"] == clicked_id]
        if not df_click.empty:
            row = df_click.iloc[0]

            @st.dialog("📋 予約の詳細・修正")
            def show_reservation_dialog(row):
                mode = st.radio("モード", ["詳細", "修正"], horizontal=True)

                if mode == "詳細":
                    st.markdown(f"**利用者：** {row['nickname']}")
                    st.markdown(f"**機器：** {row['equipment']}")
                    st.markdown(f"**開始：** {row['start_datetime']}")
                    st.markdown(f"**終了：** {row['end_datetime']}")
                    notes_val = str(row.get('notes', '')).strip()
                    if notes_val and notes_val != "nan":
                        st.markdown(f"**備考：** {notes_val}")
                    st.markdown("---")
                    confirm = st.checkbox("本当に削除してよいですか？")
                    _, col_center, _ = st.columns([1, 2, 1])
                    with col_center:
                        if st.button("🗑️ 削除する", disabled=not confirm, type="primary", use_container_width=True):
                            delete_reservation(int(row["id"]))
                            st.rerun()

                else:  # 修正モード
                    user_options = ["名前を選択してください"] + USERS
                    current_nick = row['nickname']
                    nick_index = user_options.index(current_nick) if current_nick in user_options else 0
                    nickname = st.selectbox("利用者", user_options, index=nick_index)

                    eq_index = equipment_list.index(row['equipment']) if row['equipment'] in equipment_list else 0
                    equipment = st.selectbox("機器を選択", equipment_list, index=eq_index)

                    try:
                        cur_start = datetime.fromisoformat(str(row['start_datetime'])[:16])
                        cur_end = datetime.fromisoformat(str(row['end_datetime'])[:16])
                    except Exception:
                        cur_start = datetime.now().replace(minute=0, second=0, microsecond=0)
                        cur_end = cur_start + timedelta(hours=1)

                    col1, col2 = st.columns(2)
                    with col1:
                        start_date = st.date_input("開始日", cur_start.date())
                        start_hour = st.selectbox(
                            "開始時間", list(range(25)), index=cur_start.hour,
                            format_func=lambda h: f"{h:02d}:00", key="edit_start"
                        )
                    with col2:
                        end_date = st.date_input("終了日", cur_end.date())
                        end_hour = st.selectbox(
                            "終了時間", list(range(25)), index=min(cur_end.hour, 24),
                            format_func=lambda h: f"{h:02d}:00", key="edit_end"
                        )

                    current_notes = str(row.get('notes', '')).strip()
                    if current_notes == "nan":
                        current_notes = ""
                    notes = st.text_area("備考（任意）", value=current_notes, height=80)

                    _, col_center, _ = st.columns([1, 2, 1])
                    with col_center:
                        if st.button("💾 修正を保存", type="primary", use_container_width=True):
                            if nickname == "名前を選択してください":
                                st.error("利用者名を選択してください。")
                            else:
                                start_dt = _combine_with_hour(start_date, start_hour)
                                end_dt = _combine_with_hour(end_date, end_hour)
                                if start_dt >= end_dt:
                                    st.error("終了日時は開始日時より後に設定してください。")
                                else:
                                    if not allow_overlap and check_conflict(equipment, start_dt, end_dt, exclude_id=int(row["id"])):
                                        st.error("⚠️ その時間は既に別の予約が入っています。")
                                    else:
                                        update_reservation(int(row["id"]), nickname, equipment, start_dt, end_dt, notes)
                                        st.success("修正しました！")
                                        st.rerun()

            show_reservation_dialog(row)
def add_noindex():
    import streamlit as st
    st.markdown(
        '<meta name="robots" content="noindex, nofollow">',
        unsafe_allow_html=True,
    )
def show_footer():
    """作成者とバージョンのフッター。バージョンは app_version.py が唯一の定義場所。"""
    import streamlit as st
    from app_version import APP_VERSION, AUTHOR, REPO_URL
    st.caption(f"📌 作成者・管理者　{AUTHOR} 　{REPO_URL}　{APP_VERSION}")
def check_password():
    import streamlit as st

    def password_entered():
        if st.session_state["password"] == st.secrets["app_password"]:
            st.session_state["password_correct"] = True
            del st.session_state["password"]
        else:
            st.session_state["password_correct"] = False

    if st.session_state.get("password_correct"):
        return

    # ブラウザに「保存済みパスワードを入れてよい欄」だと認識させる。
    # autocomplete を指定しないと Streamlit は password 入力に自動で
    # "new-password" を付けるため、Chrome は自動入力を抑止してしまう。
    st.text_input("パスワードを入力", type="password",
                  autocomplete="current-password",
                  on_change=password_entered, key="password")

    if st.session_state.get("password_correct") is False:
        st.error("😕 パスワードが違います")

    st.stop()
