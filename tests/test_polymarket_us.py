import unittest
from copy import deepcopy
from datetime import datetime, timezone
from kalshi_edge.bootstrap import polymarket_us as p

NOW = int(datetime(2026, 12, 3, 8, 37, tzinfo=timezone.utc).timestamp())
SLUG = 'cpc-btc-updown-15m-2026-12-03-0830z'
MARKET = {'market': {'slug': SLUG, 'active': True, 'closed': False,
    'description': 'Bitcoin Up or Down', 'assetPriceTerms': {
    'asset': {'assetClass': 'ASSET_CLASS_CRYPTO', 'symbol': 'btc'},
    'windowStart': '2026-12-03T08:30:00Z', 'windowEnd': '2026-12-03T08:45:00Z',
    'indexSymbol': 'example-index', 'priceToBeat': {'value': '95000.25', 'currency': 'USD'}},
    'marketSides': [{'description': 'Down', 'long': False}, {'description': 'Up', 'long': True}]}}

class PolymarketTests(unittest.TestCase):
    def test_slug_round(self):
        self.assertEqual(p.round_slug(NOW), SLUG)
        self.assertEqual(p.round_slug(NOW + 480), 'cpc-btc-updown-15m-2026-12-03-0845z')

    def test_metadata(self):
        m = p.parse_market(MARKET, SLUG, NOW)
        self.assertEqual(m['strike'], 95000.25)
        self.assertEqual(m['seconds_remaining'], 480)
        self.assertTrue(m['up_is_long'])

    def test_pending_strike_is_never_used(self):
        x = deepcopy(MARKET)
        terms = x['market']['assetPriceTerms']
        terms['pendingPriceToBeat'] = terms.pop('priceToBeat')
        self.assertIsNone(p.parse_market(x, SLUG, NOW)['strike'])

    def test_bad_round_or_asset_rejected(self):
        for k, v in [('windowEnd', '2026-12-03T08:46:00Z'), ('asset', {'assetClass':'ASSET_CLASS_CRYPTO','symbol':'eth'})]:
            x = deepcopy(MARKET)
            x['market']['assetPriceTerms'][k] = v
            with self.assertRaises(ValueError): p.parse_market(x, SLUG, NOW)
        with self.assertRaises(ValueError): p.parse_market(MARKET, SLUG, NOW+480)

    def test_price_ignores_gap_fill_and_in_progress(self):
        series = {'series':[{'asset':{'assetClass':'ASSET_CLASS_CRYPTO','symbol':'btc'},'currency':'USD','bucket':'ASSET_PRICE_BUCKET_1S','candles':[
            {'timestamp':NOW-2,'close':'95001.23','tickCount':1},
            {'timestamp':NOW-1,'close':'99999','tickCount':0},
            {'timestamp':NOW,'close':'99998','tickCount':1}]}]}
        self.assertEqual(p.parse_reference(series,NOW), (95001.23,NOW-1))
        self.assertEqual(p.parse_reference(series,NOW+20), (None,None))

    def test_crossed_book_rejected_and_down_long_mapped(self):
        b={'marketData':{'marketSlug':SLUG,'state':'MARKET_STATE_OPEN','bestBid':{'value':.30,'currency':'USD'},'bestAsk':{'value':.40,'currency':'USD'}}}
        self.assertAlmostEqual(p.parse_book(b,SLUG,False)['up_bid'],.60)
        self.assertAlmostEqual(p.parse_book(b,SLUG,False)['up_ask'],.70)
        b['marketData']['bestBid']['value']=.50
        with self.assertRaises(ValueError): p.parse_book(b,SLUG,True)
