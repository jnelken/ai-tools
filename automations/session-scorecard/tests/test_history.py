from datetime import datetime
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history as h


class Trends(unittest.TestCase):
    end = datetime(2026,12,16,tzinfo=h.collect.NY)

    def test_calendar(self):
        windows = h.periods(self.end)
        weeks = [r for r in windows if r[0]=='week']
        self.assertEqual(len(weeks),13)
        self.assertTrue(weeks[-1][-1])
        self.assertEqual(sum(not r[-1] for r in weeks),12)
        self.assertEqual(len([r for r in windows if r[0]=='day']),86)
        self.assertEqual(h.date(weeks[-2][1]),'2026-12-07')
        self.assertEqual([h.date(r[1]) for r in windows if r[0]=='month'],
                         ['2026-09-21','2026-10-01','2026-11-01','2026-12-01'])

    def test_aggregate_only(self):
        def turn(day, text):
            return h.collect.Turn('claude','private',self.end-h.DAY*day,'',text,'assistant','id',None,1)
        with patch.object(h.collect,'collect',return_value=([turn(1,'wrong fix'),turn(2,'done?')],{})):
            data = h.host_rows(self.end)
        self.assertNotIn('private',json.dumps(data))
        self.assertNotIn('wrong',json.dumps(data))
        self.assertEqual(data[2][98][0],[2,1,1,1,None])
        self.assertIsNone(data[2][0][0])

    def test_pagination(self):
        def page(n, more):
            return json.dumps({'data':{'search':dict(issueCount=2, nodes=[
                dict(id=n,createdAt='2026-12-14T02:00:00Z',mergedAt='2026-12-14T04:00:00Z')],
                pageInfo=dict(hasNextPage=more,endCursor='cursor'))}})
        with patch.object(h.subprocess,'check_output',side_effect=[page(1,True),page(2,False)]):
            rows=h.github(self.end-h.DAY*7,self.end)
        self.assertEqual([(h.date(t),hours) for t,hours in rows],[('2026-12-13',2)]*2)
        with patch.object(h.subprocess,'check_output',return_value=page(1,False)):
            with self.assertRaises(ValueError):
                h.github(self.end-h.DAY*7,self.end)
