"""
scheduler.py - Daily schedule precomputation for adversary_v1
Generates a realistic viewing schedule with random intervals at midnight.
"""

import json
import random
import yaml
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict


class DailyScheduler:
    """Precomputes a full day of randomized viewing sessions at midnight."""
    
    def __init__(self, config_path: str = "config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.behavior = self.config['daily_behavior']
        self.schedules_dir = Path("data/schedules")
        self.schedules_dir.mkdir(parents=True, exist_ok=True)
        
        # Load stream pool
        with open(self.config['stream_pool_url'], 'r') as f:
            self.stream_pool = json.load(f)
    
    def generate_daily_schedule(self, target_date: datetime = None) -> Dict:
        """
        Generate a full day's schedule with randomized parameters.
        
        Returns a dict with:
        - date: ISO format date string
        - sessions: list of viewing sessions
        - total_watch_time: total minutes of watching
        - total_downtime: total minutes of downtime
        """
        if target_date is None:
            target_date = datetime.now()
        
        # Seed randomness based on date for reproducibility
        date_seed = int(target_date.strftime('%Y%m%d'))
        random.seed(date_seed)
        
        num_streams = random.randint(
            self.behavior['min_streams'],
            self.behavior['max_streams']
        )
        
        # Randomly select streams for today (with replacement for pool < num_streams)
        selected_streams = random.choices(
            self.stream_pool['streams'],
            k=num_streams
        )
        
        # Generate time slots throughout the day (24 hours = 1440 minutes)
        day_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
        available_minutes = list(range(0, 1440))  # Minutes in a day
        random.shuffle(available_minutes)
        
        sessions = []
        for i, stream in enumerate(selected_streams):
            # Pick random start minute from available slots
            start_minute = available_minutes.pop(0)
            
            # Random watch duration
            watch_duration = random.randint(
                self.behavior['min_watch_minutes'],
                self.behavior['max_watch_minutes']
            )
            
            # Random downtime before next session
            downtime = random.randint(
                self.behavior['min_downtime_minutes'],
                self.behavior['max_downtime_minutes']
            )
            
            session = {
                'session_id': f"adv_{target_date.strftime('%Y%m%d')}_{i:03d}",
                'stream_url': stream['url'],
                'stream_name': stream['name'],
                'scheduled_start': (day_start + timedelta(minutes=start_minute)).isoformat(),
                'watch_duration_seconds': watch_duration * 60,
                'downtime_after_seconds': downtime * 60,
                'account_index': random.randint(0, len(self.config['accounts']) - 1),
                'chat_enabled': stream.get('chat_enabled', True),
                'priority': stream.get('priority', 'normal')  # 'normal' or 'priority'
            }
            
            sessions.append(session)
        
        # Sort sessions by start time
        sessions.sort(key=lambda s: s['scheduled_start'])
        
        schedule = {
            'date': target_date.strftime('%Y-%m-%d'),
            'generated_at': datetime.now().isoformat(),
            'sessions': sessions,
            'total_sessions': len(sessions),
            'total_watch_minutes': sum(s['watch_duration_seconds'] for s in sessions) // 60,
            'total_downtime_minutes': sum(s['downtime_after_seconds'] for s in sessions) // 60
        }
        
        # Save to disk
        schedule_file = self.schedules_dir / f"schedule_{target_date.strftime('%Y%m%d')}.json"
        with open(schedule_file, 'w') as f:
            json.dump(schedule, f, indent=2)
        
        return schedule
    
    def load_today_schedule(self) -> Dict:
        """Load today's precomputed schedule."""
        today = datetime.now().strftime('%Y%m%d')
        schedule_file = self.schedules_dir / f"schedule_{today}.json"
        
        if not schedule_file.exists():
            raise FileNotFoundError(
                f"No schedule for today. Run generate_daily_schedule() first."
            )
        
        with open(schedule_file, 'r') as f:
            return json.load(f)
    
    def get_next_session(self, schedule: Dict, current_time: datetime) -> Dict:
        """Get the next upcoming session based on current time."""
        for session in schedule['sessions']:
            start_time = datetime.fromisoformat(session['scheduled_start'])
            if start_time > current_time and session.get('status', 'pending') == 'pending':
                return session
        return None
    
    def mark_session_complete(self, session_id: str, actual_duration: int):
        """Mark a session as completed with actual watch duration."""
        today = datetime.now().strftime('%Y%m%d')
        schedule_file = self.schedules_dir / f"schedule_{today}.json"
        
        with open(schedule_file, 'r') as f:
            schedule = json.load(f)
        
        for session in schedule['sessions']:
            if session['session_id'] == session_id:
                session['status'] = 'completed'
                session['actual_duration_seconds'] = actual_duration
                session['completed_at'] = datetime.now().isoformat()
                break
        
        with open(schedule_file, 'w') as f:
            json.dump(schedule, f, indent=2)