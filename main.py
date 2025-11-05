import os
import re
import tempfile
import datetime
import threading
import logging
import speech_recognition as sr
from gtts import gTTS
import pygame
from langdetect import detect
import google.generativeai as genai
from PyQt5 import QtWidgets, QtCore, QtGui

# ===============================
# CONFIGURATION
# ===============================
logging.basicConfig(filename="assistant.log", level=logging.INFO,
                    format="%(asctime)s - %(levelname)s - %(message)s")

genai.configure(api_key="YOUR_GEMINI_API_KEY_HERE")  
model = genai.GenerativeModel("gemini-2.5-flash")

lang_map = {"hi": "hi-IN", "te": "te-IN", "en": "en-IN"}
tts_lang_map = {"hi": "hi", "te": "te", "en": "en"}

recognizer = sr.Recognizer()
recognizer.energy_threshold = 300
recognizer.dynamic_energy_threshold = True
recognizer.pause_threshold = 0.6

pygame.mixer.init()

PREF_FILE = "user_lang_pref.txt"


# ===============================
# UTILITIES
# ===============================
def stop_audio():
    """Stop any currently playing audio."""
    if pygame.mixer.music.get_busy():
        pygame.mixer.music.stop()


def clean_text_for_speech(text):
    """Remove unwanted symbols for TTS clarity."""
    return re.sub(r"[^A-Za-z0-9\u0900-\u097F\u0C00-\u0C7F\s]", "", text)


def speak(text, lang='en'):
    """Convert text to speech and play it."""
    stop_audio()
    gtts_lang = tts_lang_map.get(lang, "en")
    text = clean_text_for_speech(text)
    try:
        tts = gTTS(text=text, lang=gtts_lang)
        temp_path = os.path.join(tempfile.gettempdir(), f"voice_{datetime.datetime.now().timestamp()}.mp3")
        tts.save(temp_path)
        pygame.mixer.music.load(temp_path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)
        os.remove(temp_path)
    except Exception as e:
        print("TTS Error:", e)


def load_language_pref():
    if os.path.exists(PREF_FILE):
        with open(PREF_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    return None


def save_language_pref(lang):
    with open(PREF_FILE, "w", encoding="utf-8") as f:
        f.write(lang)


# ===============================
# SPEECH RECOGNITION
# ===============================
def listen_and_detect():
    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.6)
        try:
            audio = recognizer.listen(source, timeout=8, phrase_time_limit=10)
        except sr.WaitTimeoutError:
            return None, None

        candidates = []
        for lang_code, locale in lang_map.items():
            try:
                text = recognizer.recognize_google(audio, language=locale)
                candidates.append((lang_code, text))
            except:
                continue

        if not candidates:
            return None, None

        scored = []
        for lang, text in candidates:
            try:
                detected = detect(text)
                score = len(text) if detected == lang else 0
            except:
                score = 0
            scored.append((score, lang, text))
        scored.sort(reverse=True)
        _, best_lang, best_text = scored[0]
        return best_text, best_lang


# ===============================
# GEMINI RESPONSE
# ===============================
def handle_text_query(query_text: str, user_lang: str) -> str:
    try:
        prompt = f"""
You are a multilingual health assistant.
Respond ONLY in {user_lang.upper()} language.

Give detailed information (200–250 words) including:
• Causes
• Symptoms
• Remedies / Preventive Measures
• Treatment Options
• medication names (if applicable)
• When to see a doctor

it should suggest the price range of operations and medicines if asked.
Use simple, clear sentences.
Avoid any *, _, -, or symbols.
Do not translate between languages.
If the query is not about health, politely refuse.
it should also provide the 
Keep it factual and based on WHO, CDC, or Mayo Clinic.
Avoid *, _, -, or any special symbols.
Do not translate between languages — reply in user's spoken language only.
Be friendly, simple, and clear.
speak clearly and professionally.
If irrelevant to health, politely refuse.
Do not translate the query,respond in the detected language.
 please note this donot translate from one language to another.
 Avoid filler phrases like 'As an AI language model'. 
 Be on topic and avoid unnecessary details.
 give some medical tips and medicine advice. 
 give accurate and reliable information. 
 give medicine information when asked. 
 give regularly used medicine names. 
 Provide practical tips and advice. 
  speak politely in {user_lang.upper()} that you can only answer health related questions.
 it should also respond if the user asks for medicine names and their uses. 
 Medical information only from trusted sources (WHO, CDC, Mayo Clinic, WebMD, NHS).


User asked: {query_text}
"""
        response = model.generate_content(prompt)
        return getattr(response, "text", "Sorry, I couldn’t generate a response.")
    except Exception as e:
        return f"Error: {e}"


# ===============================
# MAIN UI
# ===============================
class VoiceHealthAssistant(QtWidgets.QWidget):
    message_signal = QtCore.pyqtSignal(str)
    status_signal = QtCore.pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self.running = False
        self.listening_thread = None
        self.first_detected_lang = load_language_pref()

        self.setWindowTitle("🩺 Health Voice Assistant")
        self.setGeometry(400, 150, 750, 650)
        self.setStyleSheet("QWidget { background-color: #E3F2FD; font-family: 'Segoe UI'; }")

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(40, 30, 40, 20)
        layout.setSpacing(15)

        title = QtWidgets.QLabel("🎙️ Health Voice Assistant")
        title.setAlignment(QtCore.Qt.AlignCenter)
        title.setStyleSheet("font-size: 28px; color: #0d47a1; font-weight: bold;")
        layout.addWidget(title)

        # Output area
        self.output_area = QtWidgets.QTextEdit()
        self.output_area.setReadOnly(True)
        self.output_area.setStyleSheet("""
            QTextEdit {
                background: white;
                border: 2px solid #64b5f6;
                border-radius: 15px;
                font-size: 17px;
                padding: 15px;
            }
        """)
        layout.addWidget(self.output_area, 1)

        # Mic + Stop Buttons
        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.setAlignment(QtCore.Qt.AlignCenter)

        self.mic_button = QtWidgets.QPushButton("🎙️")
        self.mic_button.setFixedSize(130, 130)
        self.mic_button.setStyleSheet("""
            QPushButton {
                background-color: #1976d2;
                border-radius: 65px;
                border: 8px solid #90caf9;
                font-size: 55px;
                color: white;
            }
        """)
        self.mic_button.clicked.connect(self.toggle_listening)
        btn_layout.addWidget(self.mic_button)

        self.stop_button = QtWidgets.QPushButton("🛑 Stop")
        self.stop_button.setFixedSize(120, 55)
        self.stop_button.setStyleSheet("""
            QPushButton {
                background-color: #d32f2f;
                color: white;
                border-radius: 10px;
                font-size: 18px;
                font-weight: bold;
            }
        """)
        self.stop_button.clicked.connect(self.stop_all)
        btn_layout.addWidget(self.stop_button)

        layout.addLayout(btn_layout)

        # Status label
        self.status_label = QtWidgets.QLabel("🎧 Auto Listening active")
        self.status_label.setAlignment(QtCore.Qt.AlignCenter)
        self.status_label.setStyleSheet("font-size: 18px; color: green; font-weight: bold;")
        layout.addWidget(self.status_label)

        # Signals
        self.message_signal.connect(self.update_output)
        self.status_signal.connect(self.update_status)

        # Start automatically after app launch
        QtCore.QTimer.singleShot(1500, self.auto_start)

    # -----------------------------
    def auto_start(self):
        self.running = True
        self.status_signal.emit("🎧 Auto Listening...", "green")
        self.start_listening()

        greeting = {
            "hi": "नमस्ते, मैं आपकी स्वास्थ्य सहायक हूं। कृपया अपना प्रश्न बोलें।",
            "te": "నమస్తే, నేను మీ ఆరోగ్య సహాయకురాలిని. దయచేసి మీ ప్రశ్న చెప్పండి.",
            "en": "Hello, I am your health assistant. Please speak your question."
        }.get(self.first_detected_lang, "Hello, I am your health assistant. Please speak your question.")
        speak(greeting, self.first_detected_lang or "en")

    # -----------------------------
    def toggle_listening(self):
        if not self.running:
            self.running = True
            self.status_signal.emit("🎧 Listening resumed...", "green")
            self.start_listening()
        else:
            self.running = False
            stop_audio()
            self.status_signal.emit("⏸️ Paused Listening", "orange")

    def start_listening(self):
        if not self.listening_thread or not self.listening_thread.is_alive():
            self.listening_thread = threading.Thread(target=self.voice_loop, daemon=True)
            self.listening_thread.start()

    # -----------------------------
    def voice_loop(self):
        while self.running:
            try:
                query, lang = listen_and_detect()
                if not query or not lang:
                    continue

                if not self.first_detected_lang:
                    self.first_detected_lang = lang
                    save_language_pref(lang)

                self.message_signal.emit(f"\n👤 You: {query}")
                self.status_signal.emit("🤖 Thinking...", "#1565c0")

                response = handle_text_query(query, lang)
                self.message_signal.emit(f"\n💬 Assistant: {response}\n")

                speak(response, lang)

            except Exception as e:
                print("Error:", e)
                continue

    def stop_all(self):
        self.running = False
        stop_audio()
        self.status_signal.emit("⛔ Assistant stopped.", "red")

    # -----------------------------
    def update_output(self, text):
        self.output_area.append(text)
        self.output_area.verticalScrollBar().setValue(
            self.output_area.verticalScrollBar().maximum())

    def update_status(self, text, color):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"font-size:18px; color:{color}; font-weight:bold;")


# ===============================
# RUN APP
# ===============================
if __name__ == "__main__":
    app = QtWidgets.QApplication([])
    window = VoiceHealthAssistant()
    window.show()
    app.exec_()
