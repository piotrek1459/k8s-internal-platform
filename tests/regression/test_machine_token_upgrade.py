"""The only schema transition enabled by M7 B is the published v0.2.5 ledger plus 0007."""
import copy
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import maintenance as m
import upgrade as u
import upgrade_host as host
from test_upgrade import inventory, metadata

MIGRATIONS = ROOT / 'broker/internal/store/migrations'


class MachineTokenUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.source = metadata()
        self.source.update(version='0.2.5', commit='9c332d4ca9f212609b15e49a558faba87402bc11', upgradeProtocol=1)
        self.target = dict(self.source, version='0.3.0', commit='d' * 40, upgradeCompatibility=u.build_contract(ROOT))
        self.plan = inventory(self.source)

    def test_only_exact_reviewed_release_and_migration_are_allowed(self):
        report = u.assessment(self.source, self.target, self.plan)
        self.assertEqual(report['assessment'], 'compatible-inputs')
        self.assertEqual(report['migration'], '0007_machine_tokens.sql')
        self.assertFalse(report['upgradeAvailable'])
        for change in (dict(version='0.2.4'), dict(commit='f' * 40), dict(upgradeProtocol=0), dict(upgradeProtocol=True)):
            source = dict(self.source, **change)
            self.assertTrue(u.assessment(source, self.target, inventory(source))['blockers'])
        for index in (0, -1):
            target = copy.deepcopy(self.target)
            target['upgradeCompatibility']['migrations'][index]['sha256'] = '0' * 64
            self.assertTrue(u.assessment(self.source, target, self.plan)['blockers'])
        source = copy.deepcopy(self.source)
        source['upgradeCompatibility']['migrations'][0]['sha256'] = '0' * 64
        self.assertFalse(u.token_transition(source, target))
        self.assertTrue(u.assessment(metadata(), self.target, inventory(metadata()))['blockers'])
        self.assertTrue(u.assessment(self.source, self.target, dict(self.plan, schemas=[]))['blockers'])

    def prepare(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        state = root / 'state'
        state.mkdir()
        override = patch.object(m, 'STATE', state)
        override.start()
        self.addCleanup(override.stop)
        self.plan.update(database=str(root / 'platform.db'), volumes=[])
        db = sqlite3.connect(self.plan['database'])
        self.addCleanup(db.close)
        db.execute('CREATE TABLE schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)')
        for migration in self.plan['schemas']:
            db.executescript((MIGRATIONS / migration).read_text())
            db.execute("INSERT INTO schema_migrations VALUES(?, 'original')", (migration,))
        db.execute("INSERT INTO administrators VALUES('admin','hash','created','updated')")
        db.execute("INSERT INTO sessions VALUES('session','admin','created','expires',NULL)")
        db.commit()
        return db

    def migrate(self, db):
        db.executescript((MIGRATIONS / u.TOKEN_MIGRATION['name']).read_text())
        db.execute("INSERT INTO schema_migrations VALUES(?, '2026-12-16T12:30:25.123456789Z')", (u.TOKEN_MIGRATION['name'],))
        db.commit()

    def test_only_empty_exact_table_and_one_new_ledger_row_are_projected(self):
        db = self.prepare()
        before = host.business_state(self.plan)
        with self.assertRaises(m.MaintenanceError):
            host.business_state(self.plan, migrated_tokens=True)
        self.migrate(db)
        self.assertEqual(host.business_state(self.plan, migrated_tokens=True), before)
        self.assertNotEqual(host.business_state(self.plan), before)
        for statement in (
                "DELETE FROM sessions", "UPDATE schema_migrations SET applied_at='changed' WHERE name LIKE '0001%'",
                "INSERT INTO schema_migrations VALUES('0008.sql','extra')", "DROP INDEX operations_app_idx",
                "CREATE TRIGGER unexpected AFTER INSERT ON sessions BEGIN DELETE FROM machine_tokens; END"):
            with self.subTest(statement=statement):
                db = self.prepare()
                self.migrate(db)
                self.assertEqual(host.business_state(self.plan, migrated_tokens=True), before)
                db.executescript(statement)
                self.assertNotEqual(host.business_state(self.plan, migrated_tokens=True), before)

    def test_invalid_ddl_existing_token_and_corrupt_ledger_fail_closed(self):
        for statement in (
                "ALTER TABLE machine_tokens ADD COLUMN plaintext TEXT",
                "INSERT INTO machine_tokens VALUES('t',zeroblob(32),'ci','a','repo','deploy','admin','now','later',NULL)",
                "DELETE FROM schema_migrations WHERE name LIKE '0007%'",
                "UPDATE schema_migrations SET applied_at='' WHERE name LIKE '0007%'"):
            with self.subTest(statement=statement):
                db = self.prepare()
                self.migrate(db)
                db.executescript(statement)
                with self.assertRaises(m.MaintenanceError):
                    host.business_state(self.plan, migrated_tokens=True)
