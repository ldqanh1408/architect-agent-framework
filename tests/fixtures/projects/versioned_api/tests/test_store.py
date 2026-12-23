from app import store


def test_first_page_has_a_cursor():
    page = store.page(None)
    assert page["total"] == 3 and page["next_cursor"] == "b2"


def test_last_page_has_no_cursor():
    assert store.page("b2")["next_cursor"] is None
