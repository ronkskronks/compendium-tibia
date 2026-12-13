import json

from compendium_tibia.modules.m1_knowledge_base.xml_import import import_dump

XML = """<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" version="0.11">
  <siteinfo><sitename>T</sitename></siteinfo>
  <page>
    <title>Rato</title><ns>0</ns><id>7</id>
    <revision><id>100</id><timestamp>2020-01-01T00:00:00Z</timestamp>
      <contributor><username>x</username><id>999</id></contributor>
      <model>wikitext</model><text bytes="3">old</text><sha1>a</sha1></revision>
    <revision><id>200</id><parentid>100</parentid><timestamp>2026-10-01T00:00:00Z</timestamp>
      <contributor><username>y</username><id>998</id></contributor>
      <model>wikitext</model><text bytes="9">{{Infobox}}</text><sha1>b</sha1></revision>
  </page>
  <page>
    <title>Usuário:Fulano</title><ns>2</ns><id>8</id>
    <revision><id>300</id><timestamp>2026-10-01T00:00:00Z</timestamp><text>x</text></revision>
  </page>
  <page>
    <title>Rat</title><ns>0</ns><id>9</id><redirect title="Rato" />
    <revision><id>150</id><timestamp>2021-01-01T00:00:00Z</timestamp><text>#REDIRECIONAMENTO [[Rato]]</text></revision>
  </page>
</mediawiki>
"""


def test_import_keeps_latest_revision_and_filters_namespaces(tmp_path):
    dump = tmp_path / "d.xml"
    dump.write_text(XML, encoding="utf-8")
    base = tmp_path / "wikis"
    res = import_dump("br", dump, "test", base, "2026-10-12T00:00:00Z")
    assert res["import"] == {"pages_in_dump": 3, "imported": 2, "kept_newer": 0, "skipped_namespace": 1,
                             "unique_pages_kept": 2}
    page = json.loads((base / "br/pages/ns0/0000/7.json").read_text(encoding="utf-8"))
    assert page["revid"] == 200 and page["content"] == "{{Infobox}}" and page["parentid"] == 100
    assert json.loads((base / "br/pages/ns0/0000/9.json").read_text(encoding="utf-8"))["redirect"] is True
    assert res["verify"]["not_stored"] == 0

    res2 = import_dump("br", dump, "test", base, None)
    assert res2["import"]["kept_newer"] == 2


def test_repeated_page_blocks_keep_highest_revision_even_with_force(tmp_path):
    xml = """<mediawiki>
  <page><title>Rato</title><ns>0</ns><id>7</id>
    <revision><id>200</id><timestamp>2026-10-01T00:00:00Z</timestamp><text>novo</text></revision></page>
  <page><title>Rato</title><ns>0</ns><id>7</id>
    <revision><id>100</id><timestamp>2020-01-01T00:00:00Z</timestamp><text>velho</text></revision></page>
</mediawiki>"""
    dump = tmp_path / "d.xml"
    dump.write_text(xml, encoding="utf-8")
    base = tmp_path / "wikis"
    for force in (False, True):
        import_dump("br", dump, "test", base, None, force=force)
        page = json.loads((base / "br/pages/ns0/0000/7.json").read_text(encoding="utf-8"))
        assert page["revid"] == 200 and page["content"] == "novo"
