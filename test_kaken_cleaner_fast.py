"""分野コードの抽出と JSON Lines への保存を検証する。"""

import json
from pathlib import Path
import tempfile
import unittest

import xmltodict

from Kaken_Cleaner_fast import KakenToTable, _field_codes, _norm_nii, _path_niis


def summary(fields):
    return xmltodict.parse(f'<summary xml:lang="ja">{fields}</summary>')["summary"]


def field(nii, path, seq="1", table="saimoku"):
    return (f'<field niiCode="{nii}" path="{path}" sequence="{seq}" '
            f'fieldTable="{table}">分野{nii}</field>')


class FieldCodesTests(unittest.TestCase):
    def test_three_levels_and_string_codes(self):
        result = _field_codes(summary(
            field("000079", "000079") + field("414", "000079000414")
            + field("415", "000079000414000415")))
        self.assertEqual(result["saimoku_list"], [{
            "seq": "1", "saimoku_nii": "415", "saimoku_name": "分野415",
            "path": "000079000414000415", "depth": 3, "parent_nii": "414",
            "ancestor_niis": ["79", "414"], "chain_ok": True}])
        self.assertEqual(result["field_nii"], "415")
        self.assertTrue(all(item["path_ok"] for item in result["field_list"]))

    def test_two_saimoku_numeric_sequence_order_and_other_table(self):
        fields = ""
        for seq, codes in (("10", (1, 2, 3, 4)), ("2", (1, 5, 6, 7))):
            for depth, nii in enumerate(codes, 1):
                fields += field(nii, "".join(f"{n:06}" for n in codes[:depth]), seq)
        fields += field("1894", "001893001894", table="tokubetsu_kenkyu")
        result = _field_codes(summary(fields))
        self.assertEqual(result["n_saimoku"], 2)
        self.assertEqual(result["multi_saimoku"], 1)
        self.assertEqual(result["saimoku_nii_all"], ["7", "4"])
        self.assertEqual(result["saimoku_nii"], "7")
        self.assertEqual(result["field_nii"], "1894")
        self.assertEqual(len(result["field_list"]), 9)
        self.assertTrue(all(item["depth"] == 4 and item["chain_ok"]
                            for item in result["saimoku_list"]))

    def test_two_levels_no_bunka_inference(self):
        result = _field_codes(summary(field("79", "000079")
                                     + field("3044", "000079003044")))
        self.assertEqual(result["saimoku_list"][0]["parent_nii"], "79")
        self.assertEqual(result["saimoku_list"][0]["depth"], 2)
        self.assertTrue(result["saimoku_list"][0]["chain_ok"])
        self.assertNotIn("bunka_nii", result)

    def test_invalid_paths_missing_codes_and_incomplete_chain(self):
        for path in (None, "", "0000791", "abcdef", "１２３４５６"):
            self.assertIsNone(_path_niis(path))
        for xml, expected in (
            (field("415", "000079000414000415"), True),
            (field("416", "000079000414000415"), False),
            (field("415", "0000791"), None),
            ('<field fieldTable="saimoku"/>', None),
        ):
            result = _field_codes(summary(xml))
            self.assertIs(result["field_list"][0]["path_ok"], expected)
            self.assertFalse(result["saimoku_list"][0]["chain_ok"])
        self.assertEqual(_norm_nii("M0001"), "M0001")
        self.assertEqual(_norm_nii("000000"), "0")
        self.assertIsNone(_norm_nii(None))

    def test_absent_fields_and_preserved_attributes(self):
        result = _field_codes(summary(
            '<category niiCode="000072" path="000072">基盤研究(C)</category>'
            '<review_section niiCode="000767" sequence="2" tableType="review_section_tokken">審査区分</review_section>'))
        self.assertEqual(result["field_list"], [])
        self.assertEqual(result["saimoku_list"], [])
        self.assertIsNone(result["field_nii"])
        self.assertEqual(result["n_saimoku"], 0)
        self.assertEqual(result["shumoku_nii"], "72")
        self.assertEqual(result["summary_lang"], "ja")
        self.assertEqual(result["review_section_list"][0]["nii"], "767")
        self.assertEqual(result["review_section_list"][0]["attrs"]["tableType"],
                         "review_section_tokken")
        result = _field_codes(summary('<field niiCode="1350" custom="値">分野</field>'))
        self.assertEqual(result["field_list"][0]["attrs"], {"custom": "値"})
        self.assertEqual(result["field_nii"], "1350")
        self.assertEqual(result["n_saimoku"], 0)

    def test_jsonlines_preserves_field_name_and_code(self):
        xml = ('<grantAwards><grantAward awardNumber="17K18091">'
               '<urlList><url>https://example.test/</url></urlList>'
               '<summary xml:lang="ja"><title>研究</title>'
               + field("79", "000079") + field("3044", "000079003044")
               + '<member sequence="1" role="principal_investigator">'
               '<personalName><fullName>研究者</fullName></personalName></member>'
               '</summary><summary xml:lang="en"><title>Research</title></summary>'
               '</grantAward></grantAwards>')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.xml"
            output = Path(directory) / "output.jsonl"
            source.write_text(xml, encoding="utf-8")
            cleaner = KakenToTable(source)
            cleaner.to_jsonlines(output)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual((cleaner.seen, cleaner.written, cleaner.failed), (1, 1, 0))
            self.assertEqual(result["field"], "分野3044")
            self.assertEqual(result["field_nii"], "3044")
            self.assertEqual(result["saimoku_nii_all"], ["3044"])


class BunyaListTests(unittest.TestCase):
    """v0.3.0：全分類表の系列ごとの最深要素（bunya_*）。"""

    KEYS = ["table", "seq", "nii", "name", "path", "depth", "parent_nii",
            "ancestor_niis", "chain_ok"]

    def test_each_table_type(self):
        cases = {
            "saimoku": field("79", "000079") + field("414", "000079000414")
            + field("415", "000079000414000415"),
            "tokubetsu_kenkyu": field("1893", "001893", table="tokubetsu_kenkyu")
            + field("1894", "001893001894", table="tokubetsu_kenkyu"),
            "senmon_bunya": field("2001", "002001", table="senmon_bunya"),
            "jigentsuki_saimoku": field("2101", "002101", table="jigentsuki_saimoku"),
            "zantei_bunya": field("2201", "002201", table="zantei_bunya"),
            "tokusetsu_bunya": field("2301", "002301", table="tokusetsu_bunya"),
        }
        expected_nii = {"saimoku": "415", "tokubetsu_kenkyu": "1894", "senmon_bunya": "2001",
                        "jigentsuki_saimoku": "2101", "zantei_bunya": "2201",
                        "tokusetsu_bunya": "2301"}
        for table, xml in cases.items():
            with self.subTest(table=table):
                result = _field_codes(summary(xml))
                self.assertEqual(len(result["bunya_list"]), 1)
                item = result["bunya_list"][0]
                self.assertEqual(list(item), self.KEYS)
                self.assertEqual(item["table"], table)
                self.assertEqual(item["nii"], expected_nii[table])
                self.assertEqual(item["name"], f"分野{expected_nii[table]}")
                self.assertTrue(item["chain_ok"])
                self.assertEqual(result["bunya_nii"], expected_nii[table])
                self.assertEqual(result["bunya_table"], table)
                self.assertEqual(result["bunya_nii_all"], [expected_nii[table]])
        item = _field_codes(summary(cases["tokubetsu_kenkyu"]))["bunya_list"][0]
        self.assertEqual((item["depth"], item["parent_nii"], item["ancestor_niis"]),
                         (2, "1893", ["1893"]))
        # 細目表以外の表は saimoku_* に入らない（既存の列は変えない）
        result = _field_codes(summary(cases["tokubetsu_kenkyu"]))
        self.assertEqual((result["saimoku_list"], result["n_saimoku"]), ([], 0))

    def test_element_without_attributes(self):
        # 名前だけの要素（nii も表もない）。表は推定しない。
        result = _field_codes(summary("<field>分子生物学</field>"))
        self.assertEqual(result["bunya_list"], [{
            "table": None, "seq": None, "nii": None, "name": "分子生物学", "path": None,
            "depth": None, "parent_nii": None, "ancestor_niis": None, "chain_ok": False}])
        self.assertIsNone(result["bunya_nii"])
        self.assertIsNone(result["bunya_table"])
        self.assertEqual(result["bunya_nii_all"], [None])
        # 実データの形：sequence はあり、fieldTable・path がない。nii はある・ない両方。
        for nii, expected in (("", None), ('niiCode="000535" ', "535")):
            result = _field_codes(summary(f'<field {nii}sequence="1">神経・脳内生理学</field>'))
            item = result["bunya_list"][0]
            self.assertEqual((item["table"], item["seq"], item["nii"], item["path"],
                              item["depth"], item["chain_ok"]),
                             (None, "1", expected, None, None, False))
            self.assertEqual((result["bunya_nii"], result["bunya_table"]), (expected, None))
        # 空の要素は field_list と同じ扱い（単独の <field/> は xmltodict で None になり、
        # field_list も空。ほかの要素と並ぶときは名前のない要素として残る）。
        self.assertEqual(_field_codes(summary("<field/>"))["bunya_list"], [])
        result = _field_codes(summary('<field>a</field><field/>'))
        self.assertEqual(len(result["field_list"]), 2)
        self.assertEqual([(b["seq"], b["name"]) for b in result["bunya_list"]], [(None, None)])

    def test_several_elements_without_attributes_take_last(self):
        # depth がないので、同じ系列の最後の要素を採る。
        result = _field_codes(summary(
            '<field niiCode="1" sequence="1">上</field>'
            '<field sequence="1">中</field>'
            '<field niiCode="3" sequence="1">下</field>'))
        self.assertEqual(len(result["bunya_list"]), 1)
        self.assertEqual((result["bunya_list"][0]["nii"], result["bunya_list"][0]["name"]),
                         ("3", "下"))
        self.assertFalse(result["bunya_list"][0]["chain_ok"])

    def test_several_sequences_order(self):
        fields = ""
        for seq, codes in (("10", (1, 2, 3, 4)), ("2", (1, 5, 6, 7))):
            for depth, nii in enumerate(codes, 1):
                fields += field(nii, "".join(f"{n:06}" for n in codes[:depth]), seq)
        fields += field("9", "000009", seq="x", table="senmon_bunya")
        fields += '<field>名前だけ</field>'
        result = _field_codes(summary(fields))
        self.assertEqual([(b["table"], b["seq"], b["nii"]) for b in result["bunya_list"]],
                         [("saimoku", "2", "7"), ("saimoku", "10", "4"),
                          ("senmon_bunya", "x", "9"), (None, None, None)])
        self.assertEqual(result["bunya_nii_all"], ["7", "4", "9", None])
        self.assertEqual((result["bunya_nii"], result["bunya_table"]), ("7", "saimoku"))

    def test_saimoku_mixed_with_other_tables(self):
        # 同じ sequence の別の表は別の系列。並びは sequence 順、同じなら現れた順。
        fields = (field("1893", "001893", table="tokubetsu_kenkyu")
                  + field("1894", "001893001894", table="tokubetsu_kenkyu")
                  + field("79", "000079") + field("3044", "000079003044")
                  + field("2101", "002101", seq="2", table="jigentsuki_saimoku")
                  + field("5", "000079000005"))
        result = _field_codes(summary(fields))
        self.assertEqual([(b["table"], b["seq"], b["nii"]) for b in result["bunya_list"]],
                         [("tokubetsu_kenkyu", "1", "1894"), ("saimoku", "1", "5"),
                          ("jigentsuki_saimoku", "2", "2101")])
        self.assertEqual((result["bunya_nii"], result["bunya_table"]), ("1894", "tokubetsu_kenkyu"))
        # 同じ深さの 3044 と 5 では後の 5 を採り、系列の nii が path と合わないので False
        saimoku_part = result["bunya_list"][1]
        self.assertFalse(saimoku_part["chain_ok"])
        self.assertEqual(result["saimoku_list"][0]["saimoku_nii"], "5")

    def test_saimoku_part_matches_saimoku_list(self):
        import random
        rng = random.Random(0)
        tables = ["saimoku", "saimoku", "tokubetsu_kenkyu", "senmon_bunya", None]
        for _ in range(500):
            xml = ""
            for _ in range(rng.randint(0, 8)):
                table, seq = rng.choice(tables), rng.choice(["1", "2", "10", None])
                codes = [rng.randint(1, 9) for _ in range(rng.randint(1, 4))]
                attrs = f' niiCode="{codes[-1]:06}"' if rng.random() > .1 else ""
                if rng.random() > .1:
                    attrs += ' path="' + "".join(f"{c:06}" for c in codes) + '"'
                if seq:
                    attrs += f' sequence="{seq}"'
                if table:
                    attrs += f' fieldTable="{table}"'
                xml += f"<field{attrs}>分野</field>"
            result = _field_codes(summary(xml))
            mine = [{"seq": b["seq"], "saimoku_nii": b["nii"], "saimoku_name": b["name"],
                     **{k: b[k] for k in self.KEYS[4:]}}
                    for b in result["bunya_list"] if b["table"] == "saimoku"]
            self.assertEqual(mine, result["saimoku_list"], xml)
            self.assertEqual(result["bunya_nii_all"], [b["nii"] for b in result["bunya_list"]])

    def test_absent_fields(self):
        result = _field_codes(summary("<title>t</title>"))
        self.assertEqual((result["bunya_list"], result["bunya_nii"], result["bunya_table"],
                          result["bunya_nii_all"]), ([], None, None, []))

    def test_columns_after_existing_columns(self):
        _, rows = convert(grant(field("1894", "001893001894", table="tokubetsu_kenkyu")))
        columns = list(rows[0])
        self.assertEqual(columns[-4:], ["bunya_list", "bunya_nii", "bunya_table", "bunya_nii_all"])
        self.assertEqual(rows[0]["bunya_nii"], "1894")


def grant(fields, number="17K18091"):
    return (f'<grantAward awardNumber="{number}">'
            '<urlList><url>https://example.test/</url></urlList>'
            '<summary xml:lang="ja"><title>研究</title>' + fields
            + '<member sequence="1" role="principal_investigator">'
            '<personalName><fullName>研究者</fullName></personalName></member>'
            '<overallAwardAmount><directCost>1000</directCost></overallAwardAmount>'
            '</summary><summary xml:lang="en"><title>Research</title></summary>'
            '</grantAward>')


def convert(xml):
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "input.xml"
        output = Path(directory) / "output.jsonl"
        source.write_text(f"<grantAwards>{xml}</grantAwards>", encoding="utf-8")
        cleaner = KakenToTable(source)
        cleaner.to_jsonlines(output)
        rows = [json.loads(line) for line in
                output.read_text(encoding="utf-8").splitlines()]
        return cleaner, rows


class PlainFieldTests(unittest.TestCase):
    """属性のない分野の要素でも、課題を出力から落とさない。"""

    def test_single_plain_field(self):
        cleaner, rows = convert(grant("<field>航空宇宙工学</field>"))
        self.assertEqual((cleaner.seen, cleaner.written, cleaner.failed), (1, 1, 0))
        row = rows[0]
        self.assertEqual(row["field"], "航空宇宙工学")
        self.assertIsNone(row["field_nii"])
        self.assertEqual(row["field_list"][0]["name"], "航空宇宙工学")
        self.assertEqual(row["n_saimoku"], 0)
        self.assertEqual(row["directCost"], 1000)

    def test_plain_field_mixed_with_attributed_fields(self):
        cleaner, rows = convert(
            grant(field("79", "000079") + "<field>名前だけ</field>"
                  + field("3044", "000079003044"))
            + grant("<field>最後が名前だけ</field><field/>", "63850161"))
        self.assertEqual((cleaner.written, cleaner.failed), (2, 0))
        self.assertEqual(rows[0]["field"], "分野3044")
        self.assertEqual(rows[0]["field_nii"], "3044")
        self.assertEqual(len(rows[0]["field_list"]), 3)
        self.assertEqual(rows[0]["saimoku_nii_all"], ["3044"])
        self.assertIsNone(rows[1]["field"])
        self.assertEqual(rows[1]["field_list"][0]["name"], "最後が名前だけ")


class SavePathTests(unittest.TestCase):
    def test_save_path_is_required(self):
        with self.assertRaises(TypeError):
            KakenToTable("input.xml").to_jsonlines()
        with self.assertRaises(TypeError):
            KakenToTable("input.xml").to_jsonlines(None)


class MemberOrderTests(unittest.TestCase):
    """英語の summary にだけいる研究者を、実行ごとに変わらない順で足す。"""

    XML = ('<grantAwards><grantAward awardNumber="1">'
           '<urlList><url>u</url></urlList><summary xml:lang="ja"><title>t</title>'
           '<member sequence="1"><personalName><fullName>代表</fullName></personalName></member>'
           '</summary><summary xml:lang="en">'
           + "".join(f'<member sequence="{n}"><personalName><fullName>en{n}</fullName>'
                     '</personalName></member>' for n in (1, 12, 3, 10, 2, 5, 4))
           + '</summary></grantAward></grantAwards>')

    def test_sequence_order_regardless_of_hash_seed(self):
        import os, subprocess, sys
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.xml"
            source.write_text(self.XML, encoding="utf-8")
            results = set()
            for seed in ("0", "1", "2", "3", "4"):
                output = Path(directory) / f"out_{seed}.jsonl"
                subprocess.run(
                    [sys.executable, "-c",
                     "import sys; from Kaken_Cleaner_fast import KakenToTable; "
                     "KakenToTable(sys.argv[1]).to_jsonlines(sys.argv[2])",
                     str(source), str(output)],
                    check=True, capture_output=True,
                    cwd=Path(__file__).resolve().parent,
                    env={**os.environ, "PYTHONHASHSEED": seed})
                row = json.loads(output.read_text(encoding="utf-8"))
                results.add(tuple(m["fullName"] for m in row["all_members"]))
            self.assertEqual(results, {("代表", "en2", "en3", "en4", "en5", "en10", "en12")})


class NameFillTests(unittest.TestCase):
    """英語側の sequence 1 を先頭に足しても、名前は同じ sequence の人に補う。"""

    def test_name_goes_to_same_sequence(self):
        xml = ('<grantAward awardNumber="1"><urlList><url>u</url></urlList>'
               '<summary xml:lang="ja"><title>t</title>'
               '<member sequence="2"><institution>A</institution></member>'
               '<member sequence="3"><institution>B</institution></member></summary>'
               '<summary xml:lang="en">'
               '<member sequence="1"><personalName><fullName>EN1</fullName></personalName></member>'
               '<member sequence="3"><personalName><fullName>EN3</fullName></personalName></member>'
               '</summary></grantAward>')
        row = KakenToTable().kaken_to_table(xmltodict.parse(xml)["grantAward"])
        self.assertEqual([(m["institution"], m["fullName"]) for m in row["all_members"]],
                         [(None, "EN1"), ("A", None), ("B", "EN3")])
        self.assertEqual(row["fullName"], "EN1")
        self.assertEqual(row["foreign_colab"], 1)


class MissingMemberTests(unittest.TestCase):
    """日本語の summary に member が無い課題も出力から落とさない。"""

    @staticmethod
    def xml(en=""):
        return ('<grantAward awardNumber="23520587"><urlList><url>u</url></urlList>'
                '<summary xml:lang="ja"><title>t</title></summary>'
                f'<summary xml:lang="en">{en}</summary></grantAward>')

    def test_no_members_anywhere(self):
        cleaner, rows = convert(self.xml())
        self.assertEqual((cleaner.written, cleaner.failed), (1, 0))
        row = rows[0]
        self.assertEqual(row["all_members"], [])
        self.assertEqual(row["n_members_in_xml"], 0)
        self.assertIsNone(row["team"])
        self.assertIsNone(row["fullName"])
        self.assertEqual(row["foreign_colab"], 0)
        self.assertEqual(row["base_institution"], [None])

    def test_members_only_in_english(self):
        row = KakenToTable().kaken_to_table(xmltodict.parse(self.xml(
            '<member sequence="2"><personalName><fullName>EN2</fullName></personalName></member>'
            '<member sequence="1"><personalName><fullName>EN1</fullName></personalName>'
            '<institution>X</institution></member>'))["grantAward"])
        self.assertEqual([m["fullName"] for m in row["all_members"]], ["EN1", "EN2"])
        self.assertEqual((row["team"], row["fullName"], row["foreign_colab"]), (1, "EN1", 1))
        row = KakenToTable().kaken_to_table(xmltodict.parse(self.xml(
            '<member sequence="1"><personalName><fullName>EN1</fullName></personalName>'
            '</member>'))["grantAward"])
        self.assertEqual((row["team"], row["fullName"]), (0, "EN1"))


class TeamTests(unittest.TestCase):
    """team は all_members の人数（英語側にだけいる研究者も含む）で決める。"""

    @staticmethod
    def row(ja, en):
        xml = ('<grantAward awardNumber="1"><urlList><url>u</url></urlList>'
               f'<summary xml:lang="ja"><title>t</title>{ja}</summary>'
               f'<summary xml:lang="en">{en}</summary></grantAward>')
        return KakenToTable().kaken_to_table(xmltodict.parse(xml)["grantAward"])

    @staticmethod
    def m(seq, name):
        return (f'<member sequence="{seq}"><personalName><fullName>{name}</fullName>'
                '</personalName></member>')

    def test_team(self):
        m = self.m
        cases = (
            (m(1, "甲"), "", 0),                                   # 1人
            (m(1, "甲") + m(2, "乙"), "", 1),                      # 日本語側に2人
            (m(1, "甲"), m(1, "A") + m(2, "B"), 1),                # 英語側にだけ2人目
            (m(1, "甲") + m(2, "乙"), m(1, "A") + m(2, "B"), 1),  # 日英とも2人
            (m(1, "甲"), m(1, "A"), 0),                            # 日英とも同じ1人
            (m(1, "甲"), m(1, "A") + m(1, "A2"), 0),               # 英語側の sequence が重複（v0.2.0 までは1）
        )
        for ja, en, expected in cases:
            with self.subTest(ja=ja, en=en):
                row = self.row(ja, en)
                self.assertEqual(row["team"], expected)
                self.assertEqual(row["team"], int(len(row["all_members"]) > 1))


if __name__ == "__main__":
    unittest.main()
