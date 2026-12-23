import law


def test_norm_unifies_tone_marks():
    assert law.norm("hoà giải, uỷ quyền, thuỷ") == law.norm("hòa giải, ủy quyền, thủy")
    assert law.norm("quý hoàn toàn") == "quý hoàn toàn"


def test_key():
    assert law.key("Luật số 51/2024/QH15") == "51/2024/QH15"
    assert law.key("248/2026/nđ-cp") == "248/2026/NĐ-CP"


def test_split_keeps_quoted_articles_in_parent():
    t = "Mở đầu\nĐiều 1. Sửa đổi\n1. Như sau:\n“Điều 5. Cũ\nĐiều 5a. Mới\nnội dung”.\nĐiều 2. Hiệu lực\nTừ 2027."
    assert [x[0] for x in law.split(t)] == ["", "1", "2"]


def test_state_uses_dates_over_snapshot():
    d = dict(base=None, effective="2027-03-01", expired=None, status="Còn hiệu lực")
    assert law.state(d, "2026-12-23").startswith("CHƯA")
    assert law.state(d, "2027-03-01") == "Còn hiệu lực"
    assert law.state(dict(d, expired="2027-07-01"), "2027-07-01").startswith("HẾT")


def test_query_makes_phrases():
    assert law.query("vốn điều lệ là gì") == '"vốn điều" OR "điều lệ"'


def test_own_number_prefers_header():
    assert law.own_number("Luật Đầu tư số 143/2025/QH15", "QUỐC HỘI") == "143/2025/QH15"
    assert law.own_number("Nghị quyết số 78/2025/UBTVQH15 Về Luật số 41/2024/QH15", "") == "78/2025/UBTVQH15"
    assert law.own_number("Quy định chi tiết", "Số: 27/2026/TT-BXD") == "27/2026/TT-BXD"


def test_effective_date():
    assert law.effective_date("Luật này có hiệu lực thi hành từ ngày 01 tháng 3 năm 2027.") == "2027-03-01"


def test_clean_drops_links():
    assert law.clean("Luật số [19/2023/QH15](/tw/x?a=1) *này*") == "Luật số 19/2023/QH15 này"


def test_own_number_ignores_cited_law():
    assert law.own_number("Quy định chi tiết", "Số: /2026/TT-BNV\nCăn cứ Luật Bảo hiểm xã hội số 41/2024/QH15") is None


def test_effective_date_ignores_dates_of_single_articles():
    t = "Luật này có hiệu lực thi hành từ ngày 01 tháng 7 năm 2027.\nĐiều 5 có hiệu lực thi hành từ ngày 01 tháng 01 năm 2028."
    assert law.effective_date(t) == "2027-07-01"


def test_split_survives_lost_closing_quote():
    t = "Điều 1. A\n“trích dẫn thiếu dấu đóng\nĐiều 2. B\nnội dung\nĐiều 3. C\nhết"
    assert [x[0] for x in law.split(t)] == ["1", "2", "3"]


def test_key_maps_cyrillic_lookalikes():
    assert law.key("436/2026/NĐ-C\u0420") == "436/2026/NĐ-CP"


def test_name_adds_year_to_consolidated_texts():
    assert law.name(dict(number="67/VBHN-VPQH", base="59/2020/QH14", issued="2025-08-15")) == "67/VBHN-VPQH@2025"
    assert law.name(dict(number="59/2020/QH14", base=None, issued="2020-06-17")) == "59/2020/QH14"
