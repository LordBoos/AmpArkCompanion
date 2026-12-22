from companion.modsettings import (
    delete_section, format_sections, get_section, parse_sections, put_section,
)

INI = "[ServerSettings]\r\nFoo=1\r\n\r\n[MyMod]\r\nA=1\r\nB=two\r\n"


def test_parse_and_get_section_case_insensitive():
    assert get_section(INI, "mymod") == ["A=1", "B=two"]
    assert list(parse_sections(INI)) == ["ServerSettings", "MyMod"]
    assert get_section(INI, "nope") is None


def test_put_replaces_and_appends():
    t = put_section(INI, "MyMod", ["A=2"])
    assert get_section(t, "MyMod") == ["A=2"] and get_section(t, "ServerSettings") == ["Foo=1"]
    assert list(parse_sections(put_section(t, "Other", ["X=1"]))) == ["ServerSettings", "MyMod", "Other"]


def test_delete_section():
    assert get_section(delete_section(INI, "MyMod"), "MyMod") is None
    assert get_section(delete_section(INI, "MyMod"), "ServerSettings") == ["Foo=1"]


def test_preamble_kept_and_duplicates_dropped():
    t = "Orphan=1\n[A]\nx=1\n[a]\nx=2\n[B]\ny=1\n"
    out = put_section(t, "A", ["x=9"])
    assert out.startswith("Orphan=1\n[A]\nx=9\n")
    assert parse_sections(out) == {"A": ["x=9"], "B": ["y=1"]}
    assert delete_section(t, "a").startswith("Orphan=1\n[B]")


def test_format_roundtrip_and_empty():
    s = {"A": ["x=1"], "B": ["y=2", "z=3"]}
    assert parse_sections(format_sections(s)) == s
    assert put_section("", "A", ["x=1"]) == "[A]\nx=1\n"
