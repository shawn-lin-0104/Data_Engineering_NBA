import copy
import csv
import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import injury_pipeline as ip


class InjuryPipelineTests(unittest.TestCase):
    def test_real_example_cross_page_and_submission_marker(self):
        path = Path('data/raw/injury_reports') / ip.EXAMPLE
        raw = ip.extract_pdf(path, ip.BASE+ip.EXAMPLE)
        before = copy.deepcopy(raw)
        rows = ip.clean_rows(raw)
        sharpe = [r for r in rows if r['player_name'] == 'Sharpe, Shaedon']
        self.assertEqual(len(sharpe), 1)
        self.assertEqual(sharpe[0]['reason'], 'Injury/Illness - Right Meniscus Surgery')
        self.assertEqual(sharpe[0]['team'], 'Portland Trail Blazers')
        self.assertEqual(sharpe[0]['game_date'], '2026-11-23')
        self.assertEqual(raw, before)
        markers = [r for r in rows if r['submission_status'] == 'not_yet_submitted']
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0]['team'], 'Denver Nuggets')
        self.assertEqual(markers[0]['player_name'], '')
        self.assertTrue(any(r['player_name']=='Dieng, Ousmane' and r['reason']=='' for r in rows))

    def test_backward_fallback_strict_tipoff_and_shared_cache(self):
        games = [dict(game_date='2026-11-16', matchup=m, tipoff_et='2026-11-16T19:00:00-05:00', schedule_game_id=str(i))
                 for i, m in enumerate(['ORL@BOS', 'CHI@CLE'])]
        calls=[]
        def download(url, folder, failures):
            calls.append(url)
            return folder/'selected.pdf' if '06_30PM' in url else None
        with tempfile.TemporaryDirectory() as d, patch.object(ip, 'download_pdf', side_effect=download):
            manifest = ip.select_reports(games, Path(d), 1, [])
        self.assertEqual(len(calls), 2)
        self.assertIn('06_45PM', calls[0])
        self.assertIn('06_30PM', calls[1])
        self.assertTrue(all(m['report_timestamp']=='2026-11-16T18:30:00-05:00' for m in manifest))

    def test_reject_tipoff_equality_and_later(self):
        for hour in ['19:00', '19:15']:
            ts = '2026-11-16T'+hour+':00-05:00'
            row = dict(game_date='2026-11-16', matchup='ORL@BOS',source_url='nba',report_timestamp=ts,player_name='A, B')
            manifest = [dict(game_date=row['game_date'],matchup=row['matchup'],source_url='nba',tipoff_et='2026-11-16T19:00:00-05:00')]
            with self.assertRaisesRegex(ValueError, 'POST-TIPOFF'):
                ip.attach_selected([row], manifest, {})

    def test_only_selected_game_and_snapshot_survive(self):
        base = dict(game_date='2026-11-16',matchup='ORL@BOS',source_url='nba1',report_timestamp='2026-11-16T18:45:00-05:00',player_name='Player, Test')
        manifest = [dict(base, tipoff_et='2026-11-16T19:00:00-05:00',schedule_game_id='1',game_id='',game_id_source='ESPN')]
        rows = [base,dict(base,source_url='nba2'),dict(base,matchup='CHI@CLE'),dict(base,game_date='2026-11-17')]
        kept = ip.attach_selected(rows,manifest,{ip.name_key('Test Player'):'123'})
        self.assertEqual(len(kept),1)
        self.assertEqual(kept[0]['player_id'],'123')
        self.assertEqual(kept[0]['game_id'],'')
        self.assertEqual(kept[0]['game_time'],'19:00:00')

    def test_dedup_ignores_page_but_preserves_different_games(self):
        row=dict(player_name='A, B',matchup='ORL@BOS',source_url='nba',page_number=1)
        kept=ip.deduplicate([row,dict(row,page_number=2),dict(row,matchup='CHI@CLE')])
        self.assertEqual(len(kept),2)
        self.assertNotEqual(kept[0]['record_key'],kept[1]['record_key'])

    def test_actual_manifest_pdf_integrity_and_clean_coverage(self):
        manifest=ip.read_csv('data/processed/report_manifest.csv')
        clean=ip.read_csv('data/processed/injury_reports_clean.csv')
        quality=json.loads(Path('data_quality_results.json').read_text())
        self.assertEqual(len(manifest),quality['total_games'])
        self.assertEqual(len(clean),quality['cleaned_record_count'])
        self.assertEqual(len({r['record_key'] for r in clean}),len(clean))
        for m in manifest:
            self.assertTrue(m['source_url'].startswith(ip.BASE))
            self.assertEqual(hashlib.sha256(Path(m['pdf_path']).read_bytes()).hexdigest(),m['sha256'])
            self.assertLess(datetime.fromisoformat(m['report_timestamp']),datetime.fromisoformat(m['tipoff_et']))
        selected={(m['game_date'],m['matchup'],m['source_url']) for m in manifest}
        self.assertTrue(all((r['game_date'],r['matchup'],r['source_url']) in selected for r in clean))
        self.assertEqual(len({r['schedule_game_id'] for r in clean}),quality['games_with_matched_injury_reports'])
        self.assertEqual(sum(f['bytes'] for f in quality['dataset_files']),quality['dataset_size_bytes'])

if __name__=='__main__':
    unittest.main()
