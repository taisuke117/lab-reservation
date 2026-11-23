import streamlit as st
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from utils import add_noindex, check_password, show_footer, load_data, reservations_to_csv

# set_page_config は最初の Streamlit コマンドである必要があるのでここで呼ぶ。
# ログイン画面は従来どおり中央寄せ（centered）、ログイン後だけ wide にする。
# session_state の読み取りは描画を伴わないので set_page_config より前でも良い。
_authed = st.session_state.get("password_correct", False)
st.set_page_config(page_title="Lab Reservation",
                   layout="wide" if _authed else "centered")
add_noindex()
check_password()  # 未認証なら内部で st.stop()

st.title("🔬 NDUP機器 予約システム")

# お知らせは notices.md に書く（新しいものを上に）。枠は高さ固定でスクロールする。
st.markdown("##### 📢 お知らせ")
_notices_file = Path(__file__).parent / "notices.md"
_notices = _notices_file.read_text(encoding="utf-8").strip() if _notices_file.exists() else ""
with st.container(height=180, border=True):
    st.markdown(_notices or "現在お知らせはありません。")

st.markdown("---")
st.subheader("カテゴリを選んでください")

col1, col2 = st.columns(2)

with col1:
    if st.button("🔪 ミクロトーム", use_container_width=True, type="primary"):
        st.switch_page("pages/1_ミクロトーム.py")
    st.caption("回転式ミクロトーム（A）／回転式ミクロトーム（B）／滑走型ミクロトーム")

    st.markdown("")

    if st.button("📦 包埋ロータリー・包埋センター", use_container_width=True, type="primary"):
        st.switch_page("pages/3_包埋ロータリー・包埋センター.py")
    st.caption("包埋ロータリー／包埋センター")

    st.markdown("")

    if st.button("🧬 分生関係", use_container_width=True, type="primary"):
        st.switch_page("pages/5_分生関係.py")
    st.caption("分生エリア／分生室")

    st.markdown("")

    if st.button("🎨 染色系列", use_container_width=True, type="primary"):
        st.switch_page("pages/7_染色系列.py")
    st.caption("染色系列（同じ時間帯に複数人で予約できます）")

with col2:
    if st.button("🪑 実験台（実験室）", use_container_width=True, type="primary"):
        st.switch_page("pages/2_実験台（実験室）.py")
    st.caption("実験台１／実験台２／実験台３ (廊下側から窓側に向かって1, 2, 3)")

    st.markdown("")

    if st.button("🎥 バーチャル撮影装置", use_container_width=True, type="primary"):
        st.switch_page("pages/4_バーチャル撮影装置.py")
    st.caption("バーチャル撮影装置")

    st.markdown("")

    if st.button("🧫 培養室", use_container_width=True, type="primary"):
        st.switch_page("pages/6_培養室.py")
    st.caption("安全キャビネット／クリーンベンチ")

st.markdown("---")
# 全体カレンダーへのボタン（一番下）
if st.button("📅 全体カレンダーを見る", use_container_width=True):
    st.switch_page("pages/8_全体カレンダー.py")

st.markdown("---")
st.subheader("データの出力")
_today = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y%m%d")
st.download_button("📥 これまでの予約状況をCSVで出力",
                   data=reservations_to_csv(load_data()),
                   file_name=f"reservations_{_today}.csv",
                   mime="text/csv", use_container_width=True)

st.markdown("---")
st.caption("📌 各カテゴリページでカレンダーの空き時間をクリック → 新規予約　／　既存の予約をクリック → 詳細・削除")
show_footer()
