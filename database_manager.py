"""
Database Manager for Total Battle Chest Tracker
Handles daily, weekly, and monthly chest tracking with automatic aggregation
"""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
import json

from scoring import is_ocr_garbage, source_of, total_points


class DatabaseManager:
    """Manage chest tracking databases with time-based aggregation"""
    
    def __init__(self, db_dir='databases', session_date=None):
        self.db_dir = Path(db_dir)
        self.db_dir.mkdir(exist_ok=True)
        
        # The date this session belongs to, fixed when the app opens. The
        # databases AND the reports both use it, so a session that runs past
        # midnight stays entirely in the period it started in. Never use
        # datetime.now() to work out which period a report covers.
        # (Passing session_date is for rebuilding past reports.)
        self.session_date = session_date or datetime.now()
        
        # Initialize current period databases
        self.daily_db = self._get_daily_db()
        self.weekly_db = self._get_weekly_db()
        self.monthly_db = self._get_monthly_db()
        
        self._init_databases()
        if session_date is None:
            self._cleanup_old_databases()
    
    def _get_daily_db(self):
        """Get the current daily database path"""
        date_str = self.session_date.strftime("%Y-%m-%d")
        return self.db_dir / f"daily_{date_str}.db"
    
    def _get_weekly_db(self):
        """Get the current weekly database path"""
        # Week runs Monday 12:00 AM (midnight) to Sunday 11:59 PM
        # The week switches at Monday 12:00 AM (start of new week)
        now = self.session_date
        
        # Get the Monday of current week
        # weekday() returns 0=Monday, 6=Sunday
        days_since_monday = now.weekday()
        week_start = now - timedelta(days=days_since_monday)
        
        # Use %W (Monday as first day) instead of %U (Sunday as first day)
        week_str = week_start.strftime("%Y-W%W")
        return self.db_dir / f"weekly_{week_str}.db"
    
    def _get_monthly_db(self):
        """Get the current monthly database path"""
        month_str = self.session_date.strftime("%Y-%m")
        return self.db_dir / f"monthly_{month_str}.db"
    
    def _init_databases(self):
        """Initialize database schemas"""
        for db_path in [self.daily_db, self.weekly_db, self.monthly_db]:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            # Player chests table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS chests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    player_name TEXT NOT NULL,
                    chest_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                )
            ''')
            
            # Player summary table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS player_summary (
                    player_name TEXT PRIMARY KEY,
                    total_chests INTEGER DEFAULT 0,
                    chest_types TEXT,
                    last_updated TEXT
                )
            ''')
            
            # Create indexes
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_player ON chests(player_name)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_timestamp ON chests(timestamp)')
            
            conn.commit()
            conn.close()
    
    def add_chest(self, player_name, chest_type):
        """Add a chest to all relevant databases"""
        timestamp = datetime.now().isoformat()
        
        # Add to daily database
        self._add_to_db(self.daily_db, player_name, chest_type, timestamp)
        
        # Add to weekly database
        self._add_to_db(self.weekly_db, player_name, chest_type, timestamp)
        
        # Add to monthly database
        self._add_to_db(self.monthly_db, player_name, chest_type, timestamp)
        
        # Update summaries
        self._update_summary(self.daily_db, player_name)
        self._update_summary(self.weekly_db, player_name)
        self._update_summary(self.monthly_db, player_name)
    
    def rename_player(self, old_name, new_name):
        """Rename a player across all current-period databases (daily,
        weekly, monthly). Used to merge an OCR-misspelled duplicate into an
        existing member's history.

        Note: like the rest of this class, this only touches the *current*
        daily/weekly/monthly databases - the same scope add_chest() and the
        stats methods already use - not older rolled-over database files.
        """
        for db_path in [self.daily_db, self.weekly_db, self.monthly_db]:
            if not db_path.exists():
                continue

            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()

            cursor.execute('''
                UPDATE chests SET player_name = ? WHERE player_name = ?
            ''', (new_name, old_name))

            # Drop the old summary row; it gets rebuilt (merged into
            # new_name's totals) by _update_summary below.
            cursor.execute('DELETE FROM player_summary WHERE player_name = ?', (old_name,))

            conn.commit()
            conn.close()

            self._update_summary(db_path, new_name)

    def correct_player_names(self, corrections):
        """Correct the player name on individual chests, in the daily,
        weekly and monthly databases together.

        corrections: {chest id in the daily database: new player name}

        A chest has a different id in each database, but add_chest() gives
        it the same timestamp and type in all three, so those identify it.
        Either every database is updated or none is.

        Returns (number of chests corrected, old names that have no chests
        left this month).
        """
        conn = sqlite3.connect(self.daily_db)
        try:
            conn.execute('ATTACH DATABASE ? AS weekly', (str(self.weekly_db),))
            conn.execute('ATTACH DATABASE ? AS monthly', (str(self.monthly_db),))
            
            corrected = 0
            old_names = set()
            new_names = set()
            with conn:  # one transaction across all three
                for chest_id, new_name in corrections.items():
                    row = conn.execute(
                        'SELECT player_name, chest_type, timestamp '
                        'FROM main.chests WHERE id = ?', (chest_id,)
                    ).fetchone()
                    if row is None or row[0] == new_name:
                        continue
                    old_name, chest_type, timestamp = row
                    
                    conn.execute(
                        'UPDATE main.chests SET player_name = ? WHERE id = ?',
                        (new_name, chest_id)
                    )
                    for period in ('weekly', 'monthly'):
                        updated = conn.execute(
                            f'UPDATE {period}.chests SET player_name = ? '
                            'WHERE timestamp = ? AND chest_type = ?',
                            (new_name, timestamp, chest_type)
                        ).rowcount
                        if updated != 1:
                            raise ValueError(
                                f"Expected one matching {period} record for "
                                f"{old_name}'s chest at {timestamp}, found "
                                f"{updated}. No corrections were saved."
                            )
                    corrected += 1
                    old_names.add(old_name)
                    new_names.add(new_name)
            
            unused = sorted(
                name for name in old_names
                if not conn.execute(
                    'SELECT 1 FROM monthly.chests WHERE player_name = ? LIMIT 1',
                    (name,)
                ).fetchone()
            )
        finally:
            conn.close()
        
        for db_path in (self.daily_db, self.weekly_db, self.monthly_db):
            for name in old_names | new_names:
                self._update_summary(db_path, name)
        
        return corrected, unused

    def _add_to_db(self, db_path, player_name, chest_type, timestamp):
        """Add a chest entry to a specific database"""
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO chests (player_name, chest_type, timestamp)
            VALUES (?, ?, ?)
        ''', (player_name, chest_type, timestamp))
        
        conn.commit()
        conn.close()
    
    def _update_summary(self, db_path, player_name=None):
        """Update player summary in a database"""
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        if player_name is None:
            # Update all players (for bulk corrections)
            cursor.execute('SELECT DISTINCT player_name FROM chests')
            players = [row[0] for row in cursor.fetchall()]
        else:
            players = [player_name]
        
        for pname in players:
            # Get total chests for player
            cursor.execute('''
                SELECT COUNT(*), GROUP_CONCAT(chest_type)
                FROM chests
                WHERE player_name = ?
            ''', (pname,))
            
            result = cursor.fetchone()
            total_chests = result[0]
            chest_types_str = result[1] if result[1] else ""
            
            # Count chest types
            chest_types_dict = {}
            if chest_types_str:
                for chest_type in chest_types_str.split(','):
                    chest_types_dict[chest_type] = chest_types_dict.get(chest_type, 0) + 1
            
            chest_types_json = json.dumps(chest_types_dict)
            
            # Update or insert summary
            cursor.execute('''
                INSERT OR REPLACE INTO player_summary (player_name, total_chests, chest_types, last_updated)
                VALUES (?, ?, ?, ?)
            ''', (pname, total_chests, chest_types_json, datetime.now().isoformat()))
        
        conn.commit()
        conn.close()
    
    def get_daily_stats(self):
        """Get statistics from daily database"""
        return self._get_stats(self.daily_db)
    
    def get_weekly_stats(self):
        """Get statistics from weekly database"""
        return self._get_stats(self.weekly_db)
    
    def get_monthly_stats(self):
        """Get statistics from monthly database"""
        return self._get_stats(self.monthly_db)
    
    def _get_stats(self, db_path):
        """Get statistics from a specific database.

        Counts come straight from the chests table - the same rows the
        leadership reports use - rather than the player_summary table.
        """
        if not db_path.exists():
            return {}
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT player_name, chest_type, COUNT(*)
            FROM chests
            GROUP BY player_name, chest_type
            ORDER BY player_name, MIN(id)
        ''')
        results = cursor.fetchall()
        conn.close()
        
        stats = {}
        for player_name, chest_type, count in results:
            player = stats.setdefault(player_name, {
                'total_chests': 0,
                'chest_types': {},      # grouped by source, for display
                'raw_chest_types': {},  # exactly as stored, for scoring
                'total_points': 0       # filled in by get_detailed_stats()
            })
            player['total_chests'] += count
            player['raw_chest_types'][chest_type] = count
            
            # Group "Barbarian Chest - Level 5 Crypt" and "Bone Chest -
            # Level 5 Crypt" into a single "Level 5 Crypt" entry
            if not is_ocr_garbage(chest_type):
                source = source_of(chest_type)
                player['chest_types'][source] = player['chest_types'].get(source, 0) + count
        
        return stats
    
    def get_detailed_stats(self, db_path, point_values):
        """Get detailed statistics with points calculation"""
        stats = self._get_stats(db_path)
        for player_data in stats.values():
            player_data['total_points'] = total_points(
                player_data['raw_chest_types'], point_values
            )
        return stats
    
    def get_all_chests(self, db_path):
        """Get all chest entries from a database"""
        if not db_path.exists():
            return []
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT player_name, chest_type, timestamp FROM chests ORDER BY timestamp')
        results = cursor.fetchall()
        
        conn.close()
        
        return [
            {
                'player_name': r[0],
                'chest_type': r[1],
                'timestamp': r[2]
            }
            for r in results
        ]
    
    def _cleanup_old_databases(self):
        """Delete databases older than 1 month"""
        cutoff_date = datetime.now() - timedelta(days=30)
        
        for db_file in self.db_dir.glob("*.db"):
            # Never delete the member roster and blocklist
            if db_file.name == "members.db":
                continue
            
            # Get file modification time
            mtime = datetime.fromtimestamp(db_file.stat().st_mtime)
            
            if mtime < cutoff_date:
                try:
                    db_file.unlink()
                    print(f"Deleted old database: {db_file}")
                except Exception as e:
                    print(f"Error deleting {db_file}: {e}")
    
    def export_to_json(self, db_path):
        """Export database to JSON format"""
        stats = self._get_stats(db_path)
        chests = self.get_all_chests(db_path)
        
        return {
            'summary': stats,
            'all_chests': chests,
            'exported_at': datetime.now().isoformat()
        }
