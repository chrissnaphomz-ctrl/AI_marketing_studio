"""One closed sale, several boards: the portfolio must count the home once.

The `api` imports sit inside the test methods on purpose. `api.config` reads
`AMS_DATA_DIR`/`AMS_DB_PATH` when it is imported, and `test_campaign_export`
relies on being the first module to import it so it can point the app at a
throw-away database; importing `api.agent` at collection time would bind the
real `data/` directory first and that test's guard would fail.
"""

import unittest


def records(rows: list[dict], side: str = "buyer") -> list[dict]:
    from api.agent import _sold_record

    return [record for record in (_sold_record(row, side) for row in rows) if record]


def v3_row(public_id: str, board: str, address: str, close_date: str, price: int | None) -> dict:
    return {
        "publicId": public_id,
        "mlsBoardCode": board,
        "closePrice": price,
        "closeDate": close_date,
        "address": {"unparsedAddress": address, "city": "Ontario",
                    "stateOrProvince": "CA", "zipCode": "91762"},
        "property": {"bedroomsTotal": 3, "bathroomsTotal": 3, "livingArea": 1593},
        "listingPropertyType": "Residential",
    }


class DedupeTest(unittest.TestCase):
    def test_same_sale_on_two_boards_counts_once(self):
        from api.agent import _dedupe

        rows = [v3_row("p-111", "CRMLS", "2874 E Bottas Priveado", "2026-09-04", 603000),
                v3_row("p-222", "CLAW", "2874 E Bottas Priveado", "2026-09-04", 603000)]
        deduped = _dedupe(records(rows))
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["boards"], ["CLAW", "CRMLS"])

    def test_different_homes_at_one_address_stay_separate(self):
        from api.agent import _dedupe

        rows = [v3_row("p-111", "CRMLS", "2874 E Bottas Priveado", "2026-09-04", 603000),
                v3_row("p-222", "CRMLS", "2874 E Bottas Priveado", "2025-03-11", 575000)]
        self.assertEqual(len(_dedupe(records(rows))), 2)

    def test_rows_without_an_address_dedupe_on_the_public_id(self):
        from api.agent import _dedupe

        rows = [v3_row("p-111", "CRMLS", "", "2026-09-04", 603000),
                v3_row("p-111", "CLAW", "", "2026-09-04", 603000),
                v3_row("p-222", "CRMLS", "", "2026-09-04", 603000)]
        self.assertEqual(len(_dedupe(records(rows))), 2)

    def test_one_board_writing_ln_and_another_lane_still_counts_once(self):
        from api.agent import _dedupe

        rows = [v3_row("p-111", "CRMLS", "15209 Ridgebriar Lane", "2025-06-23", None),
                v3_row("p-222", "CLAW", "15209 Ridgebriar Ln", "2025-06-23", None)]
        self.assertEqual(len(_dedupe(records(rows, "seller"))), 1)


class AddressIdentityTest(unittest.TestCase):
    def test_suffixes_and_directions_share_one_spelling(self):
        from api.agent import _address_identity

        self.assertEqual(_address_identity("15209 Ridgebriar Lane  "),
                         _address_identity("15209 RIDGEBRIAR LN."))
        self.assertEqual(_address_identity("2874 E Bottas Priveado"),
                         _address_identity("2874 East Bottas Priveado"))

    def test_different_houses_keep_different_identities(self):
        from api.agent import _address_identity

        self.assertNotEqual(_address_identity("2874 E Bottas Priveado"),
                            _address_identity("2876 E Bottas Priveado"))


if __name__ == "__main__":
    unittest.main()
