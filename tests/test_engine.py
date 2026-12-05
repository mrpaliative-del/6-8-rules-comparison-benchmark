
import unittest
from app.engine import evaluate_fixture

def row(mid, date, home, away, hg, ag, hs=12, aws=10, status="finished"):
    return {"match_id":mid,"kickoff_at":date,"status":status,"home_team":home,"away_team":away,
            "home_goals":hg,"away_goals":ag,"home_shots":hs,"away_shots":aws}

class EngineTests(unittest.TestCase):
    def test_core_history_and_conditional_review(self):
        rows=[]
        # Home team's overall five: 4 wins, one draw; goals 15 for, 3 against.
        for i,(hg,ag) in enumerate([(3,0),(3,1),(2,0),(4,1),(3,1)]):
            rows.append(row(f"h{i}",f"2026-01-{i+1:02d}T12:00:00+00:00","Home FC",f"Opponent H{i}",hg,ag,hs=None,aws=None))
        # Away team's overall five: 4 losses, one draw; goals 3 for, 10 against.
        for i,(hg,ag) in enumerate([(2,0),(2,1),(2,0),(1,1),(3,1)]):
            rows.append(row(f"a{i}",f"2026-02-{i+1:02d}T12:00:00+00:00",f"Opponent A{i}","Away FC",hg,ag,hs=None,aws=None))
        fixture={"match_id":"upcoming","kickoff_at":"2026-03-01T12:00:00+00:00","home_team":"Home FC","away_team":"Away FC"}
        result=evaluate_fixture(fixture,rows)
        self.assertEqual(result["status"],"REVIEW")
        self.assertEqual(len(result["rules"]),8)
        self.assertTrue(all(r["status"]=="PASS" for r in result["rules"][:6]))
        self.assertEqual(result["rules"][6]["status"],"REVIEW")
        self.assertEqual(result["rules"][7]["status"],"REVIEW")

    def test_insufficient_history_review(self):
        fixture={"match_id":"x","kickoff_at":"2026-03-01T12:00:00+00:00","home_team":"H","away_team":"A"}
        self.assertEqual(evaluate_fixture(fixture,[row("1","2026-01-01T00:00:00+00:00","H","A",1,0)])["status"],"REVIEW")

if __name__ == "__main__":
    unittest.main()
