"""Control values from the SlabCalc app's own tests (slabcalc-app test/calc_test.dart, origin/main 985e1a1), through the
MCP client the way ChatGPT or Claude would call the tools.  Run: python -m unittest discover tests"""
import asyncio
import math
import unittest

from slabcalc_mcp import core as c


def call(tool, args):
    from mcp import Client

    from slabcalc_mcp import server

    async def run():
        async with Client(server.server) as client:
            return await client.call_tool(tool, args)

    r = asyncio.run(run())
    return (not r.is_error, r.structured_content if not r.is_error else r.content[0].text)


class Core(unittest.TestCase):
    def test_bags_per_unit(self):
        # calc_test.dart "a cubic yard of 80 lb bags is 45 bags" and "a cubic metre of 25 kg bags (11.5 L) is 87 bags".
        self.assertEqual([b.bags_for(27) for b in c.LB_BAGS], [45, 60, 90])
        m3 = 1 / c.M3_PER_FT3
        self.assertEqual([b.bags_for(m3) for b in c.KG_BAGS], [87, 72])
        # "your own bag": 50 lb at 0.4 ft³ comes first, 27 / 0.4 = 67.5 → 68.
        own = c.bag_sizes(False, (50, 0.4))
        self.assertEqual([b.label for b in own], ["50 lb", "80 lb", "60 lb", "40 lb"])
        self.assertEqual(own[0].bags_for(27), 68)

    def test_mixer_and_order_rounding(self):
        # "mixer batches: 2 bags at a time" and "extra and ready-mix rounding to a quarter yard".
        self.assertEqual([c.mixer_batches(n) for n in (94, 95, 1, 0)], [47, 48, 1, 0])
        self.assertEqual(c.order_rounded(27 * 2.26, False), 2.5)
        self.assertEqual(c.order_rounded(27 * 2.0, False), 2.0)
        for q in range(1, 41):  # a volume already on a quarter step is ordered as it is
            self.assertEqual(c.order_rounded(q / 4 / c.M3_PER_FT3, True), q / 4)

    def test_volume_display_third_decimal(self):
        # "a volume just over a ¼ step shows a third decimal".
        self.assertEqual(c.volume_display(1.7525 * 27, False), 1.753)
        self.assertEqual(c.volume_display(2.0004 * 27, False), 2.001)
        self.assertEqual(c.volume_display(1.75 * 27, False), 1.75)
        self.assertEqual(c.volume_display(2.252 / c.M3_PER_FT3, True), 2.252)

    def test_shapes(self):
        # "stairs: n(n+1)/2 blocks", "round tube 12\" × 4 ft", "post holes: hole minus the post above the base".
        self.assertEqual(c.stairs(3, 1, 1, 1), 6)
        self.assertEqual(c.stairs(3, 1, 1, 1, platform=3), 12)
        self.assertAlmostEqual(c.cylinder(1, 4), 3.14159, places=4)
        hole = c.cylinder(10 / 12, 2)
        post = 3.5 / 12 * 3.5 / 12 * (2 - 0.5)
        self.assertAlmostEqual(c.post_holes(4, 10 / 12, 2, 3.5 / 12 * 3.5 / 12, 0.5), 4 * (hole - post), places=9)

    def test_rebar_lapped(self):
        # "bars longer than a stick are lapped": 30.5 × 4.5 ft, #4 at 1 ft, lap 20 in, 20 ft sticks → 17 pieces.
        g = c.rebar_grid(30.5, 4.5, 1, 0.25, 20, 20 / 12, c.BARS["#4"])
        self.assertEqual((g.bars_long, g.bars_short, g.pieces), (5, 31, 17))
        self.assertEqual(c.pieces_for(5, 30, 20, 20 / 12), (10, 1))
        self.assertEqual(c.pieces_for(10, 9, 20)[0], 5)
        # Canadian 20M: 19.5 mm, 2.355 kg/m (CSA G30.18).
        self.assertAlmostEqual(c.BARS["20M"].kg_per_m, 2.355, places=9)

    def test_tape_parse_and_format(self):
        # calc_test.dart "parses tape-measure notation into feet" and "formats to the nearest eighth".
        self.assertAlmostEqual(c.parse_length("12'6½\"", False, "ft")[0], 12 + 6.5 / 12)
        self.assertAlmostEqual(c.parse_length("12' 6 1/2\"", False, "ft")[0], 12 + 6.5 / 12)
        self.assertAlmostEqual(c.parse_length("12'-6\"", False, "ft")[0], 12.5)
        self.assertEqual(c.parse_length("150\"", False, "ft")[0], 12.5)
        self.assertEqual(c.parse_length("12.5", False, "ft")[0], 12.5)
        self.assertAlmostEqual(c.parse_length("⅜\"", False, "ft")[0], 0.375 / 12)
        self.assertAlmostEqual(c.parse_length("375 cm", True, "ft")[0] * c.M_PER_FT, 3.75)
        for bad in ("'", '"', "12'\"", "6\"1", "6½½", "6.5½", "1.2.3", "1/3\""):
            self.assertIsNone(c.parse_length(bad, False, "ft"), bad)
        self.assertEqual(c.fmt_feet_inches(12 + 6.5 / 12), "12' 6½\"")
        self.assertEqual(c.fmt_feet_inches(20), "20'")
        self.assertEqual(c.fmt_feet_inches(8.5 / 12), '8½"')
        self.assertEqual(c.fmt_feet_inches(0.03 / 12), '0"')
        self.assertEqual(c.fmt_inches(18.5 / 12), '18½"')


class Tools(unittest.TestCase):
    def test_slab_10x10x4(self):
        # calc_test.dart "slab 10 × 10 × 4\" is 1.23 yd³ (33.3 ft³)", here with no extra.
        ok, r = call("estimate_concrete_slab", {"rectangles_ft_or_m": [{"length": 10, "width": 10}],
                                                "thickness_in_or_cm": 4, "extra_percent": 0})
        self.assertTrue(ok, r)
        self.assertEqual(r["volume"], 1.23)
        self.assertEqual(r["volume_unit"], "yd³")
        self.assertAlmostEqual(r["volume_ft3"], 33.33, places=2)
        self.assertEqual(r["ready_mix_order"], 1.25)
        self.assertEqual(r["bags"][0], {"bag": "80 lb", "yield_per_bag": 0.6, "yield_unit": "ft³", "bags": 56,
                                        "total_weight": 4480, "weight_unit": "lb", "own_bag": False})
        self.assertEqual(r["mixer_batches"], 28)
        self.assertIn("utm_source=mcp", r["more"]["app_page"])
        self.assertIn("concrete-slab-calculator", r["more"]["web_calculator"])

    def test_metric_slab(self):
        # calc_test.dart "metric: a 6 × 4 m slab at 10 cm with 10 % extra orders 2.75 m³ or 230 bags of 25 kg".
        ok, r = call("estimate_concrete_slab", {"rectangles_ft_or_m": [{"length": 6, "width": 4}],
                                                "thickness_in_or_cm": 10, "units": "metric"})
        self.assertTrue(ok, r)
        self.assertEqual(r["volume"], 2.64)
        self.assertEqual(r["ready_mix_order"], 2.75)
        self.assertEqual(r["bags"][0]["bag"], "25 kg")
        self.assertEqual(r["bags"][0]["bags"], 230)
        self.assertEqual(r["details"]["thicker_by"], "1 cm")

    def test_thickened_edge_and_small_pour(self):
        # A 12 × 10 ft shed slab, 4 in, 12 × 12 in edge: band area 120 − 10 × 8 = 40 ft² × 8 in deeper = 26.67 ft³.
        ok, r = call("estimate_concrete_slab", {"rectangles_ft_or_m": [{"length": 12, "width": 10}],
                                                "thickness_in_or_cm": 4, "thickened_edge": True,
                                                "extra_percent": 0})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["volume_ft3"], 40 + 40 * 8 / 12, places=2)
        ok, r = call("estimate_concrete_slab", {"shape": "area", "area_ft2_or_m2": 16, "thickness_in_or_cm": 4})
        self.assertTrue(ok, r)
        self.assertTrue(r["small_pour"])  # 5.87 ft³: bags lead
        self.assertTrue(r["answer"].startswith("10 × 80 lb"))

    def test_post_holes_and_column(self):
        ok, r = call("estimate_concrete_footing_column_post", {
            "kind": "post_holes", "count": 4, "diameter_in_or_cm": 10, "depth_in_or_cm": 24, "extra_percent": 0})
        self.assertTrue(ok, r)
        expected = c.post_holes(4, 10 / 12, 2, 3.5 / 12 * 3.5 / 12, 0.5)
        self.assertAlmostEqual(r["volume_ft3"], round(expected, 2))
        ok, r = call("estimate_concrete_footing_column_post", {
            "kind": "round_column", "count": 1, "diameter_in_or_cm": 12, "height_ft_or_m": 4, "extra_percent": 0})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["volume_ft3"], 3.14, places=2)
        ok, r = call("estimate_concrete_footing_column_post", {
            "kind": "post_holes", "diameter_in_or_cm": 4, "depth_in_or_cm": 24})
        self.assertFalse(ok)
        self.assertIn("does not fit", r)

    def test_wall_forms(self):
        # calc_test.dart "a 40 ft × 4 ft wall takes 5 sheets of 4×8 a face, 10 in all".
        ok, r = call("estimate_concrete_footing_column_post", {
            "kind": "wall", "length_ft_or_m": 40, "height_ft_or_m": 4, "width_in_or_cm": 8, "extra_percent": 5})
        self.assertTrue(ok, r)
        self.assertEqual(r["details"]["plywood_sheets_4x8_both_faces"], 10)
        self.assertAlmostEqual(r["volume_ft3"], 40 * 4 * 8 / 12 * 1.05, places=2)

    def test_stairs(self):
        ok, r = call("estimate_concrete_stairs", {"steps": 3, "rise_in_or_cm": 12, "run_in_or_cm": 12,
                                                  "width_ft_or_m": 1, "landing_in_or_cm": 36, "extra_percent": 0})
        self.assertTrue(ok, r)
        self.assertEqual(r["volume_ft3"], 12)

    def test_rebar_grid(self):
        # calc_test.dart "20 × 12 slab, #4 at 16\" o.c., 3\" from the edges, 20' sticks": 10 × 19.5 + 16 × 11.5, 26.
        ok, r = call("estimate_rebar_grid", {"length_ft_or_m": 20, "width_ft_or_m": 12, "spacing_in_or_cm": 16})
        self.assertTrue(ok, r)
        self.assertEqual((r["along_length"]["bars"], r["along_length"]["length"]), (10, 19.5))
        self.assertEqual((r["across_width"]["bars"], r["across_width"]["length"]), (16, 11.5))
        self.assertEqual(r["sticks_to_buy"], 26)
        self.assertAlmostEqual(r["total_weight"], round((10 * 19.5 + 16 * 11.5) * 0.668, 1))
        self.assertEqual(r["lap_length"], 20)
        # "rebar at other spacings": the 16 in row is the same 26 sticks, closer bars need more steel.
        rows = r["by_spacing"]
        self.assertEqual(rows[1]["sticks"], 26)
        self.assertTrue(all(rows[i]["total_weight"] < rows[i - 1]["total_weight"] for i in range(1, len(rows))))

    def test_tape(self):
        # calc_test.dart "12' 6½\" + 4' 3¾\" − 8⅜\" × 3 = 48' 5⅝\"".
        ok, r = call("calculate_tape_measure", {"steps": [
            {"value": "12' 6½\""}, {"op": "+", "value": "4' 3 3/4\""}, {"op": "-", "value": "8⅜\""},
            {"op": "*", "value": "3"}]})
        self.assertTrue(ok, r)
        self.assertEqual(r["total"], "48' 5⅝\"")
        self.assertEqual(r["total_ascii"], "48' 5-5/8\"")
        self.assertAlmostEqual(r["total_in"], 581.625)
        ok, r = call("calculate_tape_measure", {"steps": [{"value": "10"}, {"op": "/", "value": "4"}]})
        self.assertTrue(ok, r)
        self.assertEqual(r["total"], "2' 6\"")
        ok, msg = call("calculate_tape_measure", {"steps": [{"value": "10"}, {"op": "/", "value": "0"}]})
        self.assertFalse(ok)
        self.assertIn("zero", msg)

    def test_limits(self):
        for tool, args in (
            ("estimate_concrete_slab", {"thickness_in_or_cm": float("inf"),
                                        "rectangles_ft_or_m": [{"length": 10, "width": 10}]}),
            ("estimate_concrete_slab", {"thickness_in_or_cm": 4, "rectangles_ft_or_m": [{"length": 1e12,
                                                                                         "width": 10}]}),
            ("estimate_concrete_slab", {"thickness_in_or_cm": 4, "rectangles_ft_or_m": []}),
            ("estimate_concrete_slab", {"thickness_in_or_cm": float("nan"), "shape": "area", "area_ft2_or_m2": 5}),
            ("estimate_concrete_slab", {"thickness_in_or_cm": 4, "rectangles_ft_or_m": [{"length": 1, "width": 1}] * 7}),
            ("estimate_concrete_stairs", {"steps": 10 ** 9, "rise_in_or_cm": 7, "run_in_or_cm": 11,
                                          "width_ft_or_m": 4}),
            ("estimate_rebar_grid", {"length_ft_or_m": 20, "width_ft_or_m": 12, "spacing_in_or_cm": 0.001}),
            ("calculate_tape_measure", {"steps": []}),
            ("calculate_tape_measure", {"steps": [{"value": "1'"}] * 51}),
            ("calculate_tape_measure", {"steps": [{"value": "1" * 41}]}),
            ("estimate_concrete_footing_column_post", {"kind": "footing", "count": 10 ** 6}),
        ):
            ok, _ = call(tool, args)
            self.assertFalse(ok, (tool, args))
        ok, msg = call("estimate_concrete_footing_column_post", {"kind": "footing"})
        self.assertFalse(ok)
        self.assertIn("length_ft_or_m", msg)  # the reason reaches the model, not just "Error executing tool"
        ok, msg = call("estimate_concrete_slab", {"thickness_in_or_cm": 4})
        self.assertFalse(ok)
        self.assertIn("rectangles_ft_or_m", msg)
        ok, msg = call("calculate_tape_measure", {"steps": [{"value": "twelve feet"}]})
        self.assertFalse(ok)
        self.assertIn("can't read", msg)


if __name__ == "__main__":
    unittest.main()
