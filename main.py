#!/usr/bin/env python3
"""
adversary_v1/main.py - Main orchestrator for the adversarial bot
Runs 24/7 as a background process on Android, executing precomputed daily schedules.
"""

import sys
import time
import signal
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import yaml
import uiautomator2 as u2

from scheduler import DailyScheduler
from chat_engine import ChatEngine
from notification_watcher import NotificationWatcher


class AdversaryV1:
    """
    Main adversarial bot controller.
    
    Lifecycle:
    1. At midnight, precompute tomorrow's schedule
    2. Throughout the day, execute scheduled viewing sessions
    3. Monitor for priority streamer notifications
    4. If priority stream detected, interrupt current session and switch
    5. During sessions, occasionally participate in chat via LLM
    """
    
    def __init__(self, config_path: str = "config.yaml"):
        # Load configuration
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        # Initialize components
        self.scheduler = DailyScheduler(config_path)
        self.chat_engine = ChatEngine(config_path)
        self.notification_watcher = NotificationWatcher(config_path)
        
        # State management
        self.current_session = None
        self.is_priority_interrupt = False
        self.running = False
        self.device = None
        
        # Connect to device
        self._connect_device()
        
        # Load accounts
        with open('data/accounts.json', 'r') as f:
            self.accounts = json.load(f)['accounts']
    
    def _connect_device(self):
        """Initialize connection to the Android device."""
        serial = self.config['device']['serial']
        try:
            self.device = u2.connect(serial) if serial else u2.connect()
            device_info = self.device.info
            print(f"[Adversary] Connected to: {device_info.get('productName', 'Unknown')}")
        except Exception as e:
            print(f"[Adversary] Failed to connect to device: {e}")
            sys.exit(1)
    
    def _login(self, account: dict):
        """Log into the streaming app with preset account credentials."""
        app_package = self.config['device']['app_package']
        
        print(f"[Adversary] Logging in as: {account['username']}")
        
        # Launch app
        self.device.app_start(app_package)
        time.sleep(3)
        
        # Navigate to login screen (adjust selectors for your app)
        try:
            # Tap login button
            self.device(text="Log In").click(timeout=5)
            time.sleep(1)
            
            # Enter credentials
            self.device(resourceId="email_field").set_text(account['email'])
            time.sleep(0.5)
            self.device(resourceId="password_field").set_text(account['password'])
            time.sleep(0.5)
            
            # Submit
            self.device(text="Log In").click(timeout=3)
            time.sleep(3)
            
            print(f"[Adversary] Login successful: {account['username']}")
            return True
            
        except Exception as e:
            print(f"[Adversary] Login failed: {e}")
            return False
    
    def _navigate_to_stream(self, stream_url: str):
        """Navigate to a specific stream URL."""
        try:
            self.device.shell(f'am start -a android.intent.action.VIEW -d "{stream_url}"')
            time.sleep(4)
            return True
        except Exception as e:
            print(f"[Adversary] Navigation failed: {e}")
            return False
    
    def _handle_priority_interrupt(self, streamer_info: dict):
        """Handle a priority streamer going live - drop current session."""
        print(f"[Adversary] PRIORITY INTERRUPT: Switching to {streamer_info['streamer_name']}")
        
        # End current session gracefully
        if self.current_session:
            print(f"[Adversary] Dropping current session: {self.current_session['session_id']}")
            self.current_session = None
        
        # Create priority session
        priority_session = {
            'session_id': f"priority_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
            'stream_url': streamer_info['url'],
            'stream_name': streamer_info['streamer_name'],
            'watch_duration_seconds': random.randint(1800, 7200),  # 30min-2hr for priority
            'account_index': random.randint(0, len(self.accounts) - 1),
            'chat_enabled': True,
            'priority': 'high'
        }
        
        self.current_session = priority_session
        self.is_priority_interrupt = True
        
        # Execute the priority session immediately
        self._execute_session(priority_session)
    
    def _execute_session(self, session: dict):
        """Execute a single viewing session with optional chat participation."""
        session_id = session['session_id']
        print(f"\n[Adversary] Starting session: {session_id}")
        print(f"[Adversary] Stream: {session['stream_name']}")
        print(f"[Adversary] Duration: {session['watch_duration_seconds']}s")
        
        # Login with assigned account
        account = self.accounts[session['account_index']]
        self._login(account)
        
        # Navigate to stream
        if not self._navigate_to_stream(session['stream_url']):
            print(f"[Adversary] Failed to start session {session_id}")
            return
        
        # Initialize chat engine for this session
        self.chat_engine.reset_session()
        
        # Watch for the specified duration
        start_time = time.time()
        elapsed = 0
        next_chat_check = time.time() + random.randint(30, 120)
        
        while elapsed < session['watch_duration_seconds']:
            # Check if we've been interrupted by priority stream
            if not self.current_session or self.current_session['session_id'] != session_id:
                print(f"[Adversary] Session {session_id} interrupted by priority stream.")
                return
            
            time.sleep(1)
            elapsed = time.time() - start_time
            
            # Chat participation logic
            if session.get('chat_enabled') and time.time() >= next_chat_check:
                if self.chat_engine.should_send_message():
                    # Capture audio for context
                    audio = self.chat_engine.capture_audio_sample(
                        self.device,
                        self.chat_engine.chat_config['transcription_sample_duration']
                    )
                    
                    # Transcribe
                    transcript = self.chat_engine.transcribe_audio(audio)
                    
                    # Generate response
                    # In production, you'd also scrape recent chat messages
                    chat_history = []  # TODO: Implement chat scraping
                    response = self.chat_engine.generate_response(transcript, chat_history)
                    
                    if response:
                        self._send_chat_message(response)
                
                # Schedule next chat check
                delay = self.chat_engine.get_delay_before_message()
                next_chat_check = time.time() + delay
            
            # Heartbeat log
            if int(elapsed) % 60 == 0:
                remaining = session['watch_duration_seconds'] - elapsed
                print(f"[Adversary] {session_id}: {int(elapsed//60)}m elapsed, {int(remaining//60)}m remaining")
        
        # Session complete
        actual_duration = int(time.time() - start_time)
        print(f"[Adversary] Session {session_id} complete. Actual duration: {actual_duration}s")
        self.scheduler.mark_session_complete(session_id, actual_duration)
    
    def _send_chat_message(self, message: str):
        """Send a message to the stream chat."""
        try:
            # Tap chat input field
            self.device(resourceId="chat_input").click(timeout=3)
            time.sleep(0.5)
            
            # Type message
            self.device(focused=True).set_text(message)
            time.sleep(0.3)
            
            # Send
            self.device.press("enter")
            
            print(f"[Adversary] Chat sent: '{message}'")
            self.chat_engine.message_count += 1
            
        except Exception as e:
            print(f"[Adversary] Failed to send chat: {e}")
    
    def _wait_for_next_session(self, delay_seconds: int):
        """Wait for the next scheduled session, checking for midnight reschedule."""
        print(f"[Adversary] Downtime: waiting {delay_seconds}s ({delay_seconds//60}min)")
        
        end_time = time.time() + delay_seconds
        while time.time() < end_time and self.running:
            # Check if midnight has passed (need new schedule)
            now = datetime.now()
            if now.hour == 0 and now.minute < 5:
                print("[Adversary] New day detected. Loading new schedule...")
                try:
                    self.today_schedule = self.scheduler.load_today_schedule()
                except FileNotFoundError:
                    print("[Adversary] No schedule for today. Generating...")
                    self.today_schedule = self.scheduler.generate_daily_schedule()
                break
            
            time.sleep(30)
    
    def _ensure_today_schedule(self):
        """Ensure we have a schedule for today."""
        try:
            self.today_schedule = self.scheduler.load_today_schedule()
            print(f"[Adversary] Loaded today's schedule: {len(self.today_schedule['sessions'])} sessions")
        except FileNotFoundError:
            print("[Adversary] No schedule found. Generating...")
            self.today_schedule = self.scheduler.generate_daily_schedule()
    
    def run(self):
        """Main 24/7 execution loop."""
        print("=" * 60)
        print("ADVERSARY V1 - Streaming Bot Red Team Tool")
        print("=" * 60)
        
        self.running = True
        
        # Setup signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._shutdown)
        signal.signal(signal.SIGTERM, self._shutdown)
        
        # Start notification watcher for priority streamers
        self.notification_watcher.start(self.device, self._handle_priority_interrupt)
        
        # Ensure we have today's schedule
        self._ensure_today_schedule()
        
        # Main execution loop
        while self.running:
            try:
                # Check if we're in a priority interrupt session
                if self.is_priority_interrupt and self.current_session:
                    self._execute_session(self.current_session)
                    self.is_priority_interrupt = False
                    self.current_session = None
                    continue
                
                # Get next scheduled session
                next_session = self.scheduler.get_next_session(
                    self.today_schedule,
                    datetime.now()
                )
                
                if next_session is None:
                    print("[Adversary] All sessions for today completed. Waiting for midnight...")
                    # Wait until near midnight
                    now = datetime.now()
                    tomorrow = now.replace(hour=0, minute=1, second=0, microsecond=0) + timedelta(days=1)
                    wait_seconds = (tomorrow - now).total_seconds()
                    if wait_seconds > 0:
                        self._wait_for_next_session(int(wait_seconds))
                    continue
                
                # Calculate wait time until next session
                next_start = datetime.fromisoformat(next_session['scheduled_start'])
                wait_seconds = (next_start - datetime.now()).total_seconds()
                
                if wait_seconds > 0:
                    self._wait_for_next_session(int(wait_seconds))
                
                # Execute the session
                self.current_session = next_session
                self._execute_session(next_session)
                self.current_session = None
                
                # Wait for downtime after session
                if next_session.get('downtime_after_seconds', 0) > 0:
                    self._wait_for_next_session(next_session['downtime_after_seconds'])
                
            except Exception as e:
                print(f"[Adversary] Error in main loop: {e}")
                import traceback
                traceback.print_exc()
                time.sleep(60)  # Wait before retrying
    
    def _shutdown(self, signum=None, frame=None):
        """Graceful shutdown handler."""
        print("\n[Adversary] Shutting down...")
        self.running = False
        self.notification_watcher.stop()
        
        if self.device:
            try:
                self.device.app_stop(self.config['device']['app_package'])
            except:
                pass
        
        sys.exit(0)


def main():
    """Entry point for adversary_v1."""
    # Schedule generation mode (run separately or at midnight via cron)
    if len(sys.argv) > 1 and sys.argv[1] == '--generate-schedule':
        scheduler = DailyScheduler()
        schedule = scheduler.generate_daily_schedule()
        print(f"Generated schedule: {schedule['total_sessions']} sessions")
        return
    
    # Normal 24/7 operation mode
    bot = AdversaryV1()
    bot.run()


if __name__ == "__main__":
    main()