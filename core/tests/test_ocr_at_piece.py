"""Clicking a line picks the piece of it under the click.

Recognition splits a detected line at wide gaps; ocr.at used to offer the
first piece, which on a contract was a comma read as nothing, so clicking
anywhere on the line said there was no text.
"""

from reglyph_core.rpc.server import _piece_at


def _ln(text, x0, x1, y0=67.0, y1=79.0):
    return {"text": text, "quad": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


LINE = [_ln("", 21, 26), _ln("如", 31, 42), _ln("《企业财税综合服务协议》", 48, 180), _ln("终止或解除，", 186, 250)]


def test_the_piece_under_the_click():
    assert _piece_at(LINE, (100, 73))["text"] == "《企业财税综合服务协议》"
    assert _piece_at(LINE, (35, 73))["text"] == "如"
    assert _piece_at(LINE, (200, 73))["text"] == "终止或解除，"


def test_a_blank_piece_is_never_offered():
    assert _piece_at(LINE, (23, 73))["text"] == "如"  # the comma read as nothing: the nearest real piece
    assert _piece_at([_ln("", 21, 26), _ln(" ", 30, 40)], (23, 73)) is None


def test_between_pieces_the_nearest_one():
    assert _piece_at(LINE, (185, 73))["text"] == "终止或解除，"
    assert _piece_at(LINE, (46, 73))["text"] == "《企业财税综合服务协议》"
    assert _piece_at([], (10, 10)) is None


# A whole page's reading of the contract (user space): the leading comma of the
# middle row is in no piece, and the box detected for a click on it can start
# after it, so the click is answered from these rows.
PAGE = [_ln("已与乙方签订", 19.1, 89.6, 52.2, 64.7), _ln("《企业财税综合服务协议》", 95.6, 227.7, 52.2, 64.7),
        _ln("如", 30.2, 41.5, 66.7, 79.1), _ln("《企业财税综合服务协议》终止或解除，", 47.5, 249.6, 66.7, 79.1),
        _ln("若已完成商事主体营业执照设立、", 18.3, 190.6, 81.1, 93.5)]


def test_beside_a_row_the_nearest_piece_of_that_row():
    for y in (67.0, 71.0, 73.0, 77.0, 79.0):
        assert _piece_at(PAGE, (21, y))["text"] == "如", y  # the comma, not the rows above or below
    assert _piece_at(PAGE, (21, 58))["text"] == "已与乙方签订"
    assert _piece_at(PAGE, (21, 88))["text"] == "若已完成商事主体营业执照设立、"


def test_far_from_any_text_nothing():
    assert _piece_at(PAGE, (5, 73)) is None  # 25 pt left of 「如」: more than two character heights
    assert _piece_at(PAGE, (300, 73)) is None  # far right of the row's last piece
    assert _piece_at(PAGE, (100, 140)) is None  # below every row
    assert _piece_at(PAGE, (21, 65.6)) is not None  # between two rows: the nearer one


def test_one_detected_line_only_within_its_height():
    upper = PAGE[:2]  # the box detected for a click just inside the middle row's top was the upper row's
    assert _piece_at(upper, (21, 67.0))["text"] == "已与乙方签订"  # a whole page would offer the nearer row
    assert _piece_at(upper, (21, 67.0), row_slack=0.0) is None  # so the whole page is read
    assert _piece_at(upper, (21, 60.0), row_slack=0.0)["text"] == "已与乙方签订"
