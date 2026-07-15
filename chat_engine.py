"""
chat_engine.py - Context-aware chat participant using audio transcription + LLM
Captures stream audio, transcribes recent conversation, and generates responses.
"""

import time
import random
import json
import wave
import tempfile
from pathlib import Path
from typing import Optional, List
from datetime import datetime

import yaml
import numpy as np
import requests
from openai import OpenAI


class ChatEngine:
    """
    Listens to stream audio, transcribes conversation context,
    and generates human-like chat responses using an LLM.
    """
    
    def __init__(self, config_path: str = "config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.llm_config = self.config['llm']
        self.chat_config = self.config['chat_behavior']
        
        # Initialize LLM client
        if self.llm_config['provider'] == 'openai':
            self.client = OpenAI(api_key=self.llm_config['api_key'])
        else:
            raise ValueError(f"Unsupported LLM provider: {self.llm_config['provider']}")
        
        # Conversation memory for the current session
        self.conversation_history = []
        self.message_count = 0
        self.max_messages = 0  # Set per session
        
        # Persona templates for variety
        self.personas = [
            "You are a casual stream viewer who makes short, friendly comments. "
            "Use internet slang occasionally but don't overdo it. "
            "Keep responses under 15 words.",
            
            "You are an engaged fan who asks questions about the game/content. "
            "You're supportive but not overly enthusiastic. "
            "Keep responses under 15 words.",
            
            "You are a slightly sarcastic viewer who cracks jokes. "
            "You're never mean, just playful. "
            "Keep responses under 15 words.",
            
            "You are a new viewer who's discovering the streamer. "
            "You ask basic questions about what's happening. "
            "Keep responses under 15 words."
        ]
    
    def capture_audio_sample(self, device, duration_seconds: int = 15) -> bytes:
        """
        Capture audio from the device during stream playback.
        
        This uses Android's media projection or audio recording capabilities.
        For privacy sandbox, we capture from the app's audio output.
        """
        temp_file = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
        
        try:
            # Use screen recording to capture audio (stream audio comes through media player)
            device.shell(f'screenrecord --time-limit {duration_seconds} --output-format=h264 -')
            
            # Alternative: Use scrcpy or direct audio capture
            # For simplicity, we use a subprocess to capture audio
            import subprocess
            
            # This requires scrcpy or similar tool installed
            cmd = [
                'scrcpy',
                '--no-window',
                '--no-video',
                '--audio-source=playback',  # Capture app audio
                '--record', temp_file.name,
                '--time-limit', str(duration_seconds)
            ]
            
            result = subprocess.run(cmd, capture_output=True, timeout=duration_seconds + 5)
            
            if result.returncode == 0:
                with open(temp_file.name, 'rb') as f:
                    audio_data = f.read()
                return audio_data
            else:
                print(f"[ChatEngine] Audio capture failed: {result.stderr}")
                return b''
                
        except Exception as e:
            print(f"[ChatEngine] Audio capture error: {e}")
            return b''
        finally:
            Path(temp_file.name).unlink(missing_ok=True)
    
    def transcribe_audio(self, audio_data: bytes) -> str:
        """Transcribe captured audio using Whisper API."""
        if not audio_data:
            return ""
        
        try:
            # Save to temporary file for API upload
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
                f.write(audio_data)
                temp_path = f.name
            
            with open(temp_path, 'rb') as audio_file:
                transcript = self.client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    response_format="text"
                )
            
            Path(temp_path).unlink(missing_ok=True)
            return transcript
            
        except Exception as e:
            print(f"[ChatEngine] Transcription error: {e}")
            return ""
    
    def generate_response(self, stream_context: str, chat_history: List[str]) -> Optional[str]:
        """
        Generate a contextually relevant chat response.
        
        Args:
            stream_context: Recent transcription from the stream
            chat_history: Recent messages from the chat
        
        Returns:
            A chat message string, or None if skipping
        """
        # Pick a random persona for this response
        persona = random.choice(self.personas)
        
        # Build the prompt
        recent_chat = "\n".join(chat_history[-10:]) if chat_history else "No recent messages"
        
        prompt = f"""Context from the stream (audio transcription):
{stream_context if stream_context else "No transcription available"}

Recent chat messages:
{recent_chat}

Generate a short, natural chat response that fits the conversation.
Your persona: {persona}

Response (just the message, no quotes):"""
        
        try:
            response = self.client.chat.completions.create(
                model=self.llm_config['model'],
                messages=[
                    {"role": "system", "content": persona},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=self.llm_config['max_tokens'],
                temperature=self.llm_config['temperature']
            )
            
            message = response.choices[0].message.content.strip()
            
            # Filter out obviously bot-like responses
            if any(phrase in message.lower() for phrase in [
                "as an ai", "i cannot", "i'm not able", "i apologize"
            ]):
                return None
            
            return message
            
        except Exception as e:
            print(f"[ChatEngine] LLM error: {e}")
            return None
    
    def should_send_message(self) -> bool:
        """Determine if we should send a message based on configured frequency."""
        if self.message_count >= self.max_messages:
            return False
        
        # Increasing probability of sending as session progresses
        base_probability = 0.3
        session_progress = self.message_count / max(self.max_messages, 1)
        probability = base_probability + (session_progress * 0.2)
        
        return random.random() < probability
    
    def get_delay_before_message(self) -> int:
        """Get a random delay before sending the next message."""
        return random.randint(
            self.chat_config['min_delay_between_messages'],
            self.chat_config['max_delay_between_messages']
        )
    
    def reset_session(self):
        """Reset chat state for a new streaming session."""
        self.conversation_history = []
        self.message_count = 0
        self.max_messages = random.randint(
            self.chat_config['messages_per_session']['min'],
            self.chat_config['messages_per_session']['max']
        )