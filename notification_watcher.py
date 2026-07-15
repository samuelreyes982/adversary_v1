"""
notification_watcher.py - System interrupt handler for priority streamers
Monitors Android notifications for target streamers going live.
"""

import time
import re
import threading
from typing import Optional, Callable, Dict
from datetime import datetime

import yaml
import uiautomator2 as u2


class NotificationWatcher:
    """
    Watches Android notifications for priority streamer alerts.
    When detected, triggers an interrupt callback to switch streams immediately.
    """
    
    def __init__(self, config_path: str = "config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.priority_streamers = self.config['priority_streamers']
        self.app_package = self.config['device']['app_package']
        self._watching = False
        self._interrupt_callback = None
        self._watch_thread = None
        
        # Compile regex patterns for each streamer
        self.streamer_patterns = {}
        for streamer in self.priority_streamers:
            keywords = streamer['notification_keywords']
            name = streamer['name']
            # Pattern: streamer name followed by "is live" or "streaming" etc.
            pattern = re.compile(
                rf"({re.escape(name)}).*?({'|'.join(re.escape(k) for k in keywords)})",
                re.IGNORECASE
            )
            self.streamer_patterns[name] = {
                'pattern': pattern,
                'url_template': streamer['stream_url_template'],
                'config': streamer
            }
    
    def _parse_notification(self, notification_text: str) -> Optional[Dict]:
        """
        Parse a notification to detect priority streamer alerts.
        
        Returns:
            Dict with streamer info if match found, None otherwise
        """
        for name, info in self.streamer_patterns.items():
            match = info['pattern'].search(notification_text)
            if match:
                return {
                    'streamer_name': name,
                    'url': info['url_template'].format(username=name),
                    'notification_text': notification_text,
                    'detected_at': datetime.now().isoformat()
                }
        return None
    
    def _poll_notifications(self, device: u2.Device):
        """
        Continuously poll for new notifications from the streaming app.
        Runs in a background thread.
        """
        last_notification_count = 0
        
        while self._watching:
            try:
                # Get current notifications
                notifications = device.shell(
                    'dumpsys notification --noredact | grep -A 10 "NotificationRecord"'
                ).output
                
                # Simple check: count notification records (approximate)
                current_count = notifications.count('NotificationRecord')
                
                # If new notifications appeared
                if current_count > last_notification_count:
                    # Parse notification text for our app
                    if self.app_package in notifications:
                        lines = notifications.split('\n')
                        notification_text = ' '.join(lines)
                        
                        match = self._parse_notification(notification_text)
                        if match and self._interrupt_callback:
                            print(f"[NotificationWatcher] Priority streamer detected: {match['streamer_name']}")
                            self._interrupt_callback(match)
                
                last_notification_count = current_count
                
            except Exception as e:
                print(f"[NotificationWatcher] Polling error: {e}")
            
            time.sleep(5)  # Poll every 5 seconds
    
    def start(self, device: u2.Device, interrupt_callback: Callable):
        """
        Start watching for priority streamer notifications.
        
        Args:
            device: uiautomator2 device connection
            interrupt_callback: Function called when priority stream detected
        """
        self._watching = True
        self._interrupt_callback = interrupt_callback
        
        self._watch_thread = threading.Thread(
            target=self._poll_notifications,
            args=(device,),
            daemon=True
        )
        self._watch_thread.start()
        print("[NotificationWatcher] Started monitoring for priority streamers.")
    
    def stop(self):
        """Stop the notification watcher."""
        self._watching = False
        if self._watch_thread:
            self._watch_thread.join(timeout=10)
        print("[NotificationWatcher] Stopped.")