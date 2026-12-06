import threading

from core import agent, mood, inference


def handle_message(user_text: str, on_complete, on_typing=None, on_stream=None, hint=None, avoid=None):
    def _run():
        try:
            with inference.avoid_provider(avoid), inference.stream_to(on_stream):
                agent.run_turn(user_text, on_complete, on_typing, hint=hint)
        except Exception as e:
            print(f"[worker] turn failed: {e}")
            on_complete(None, mood.load_mood_with_time_delay(), None)

    threading.Thread(target=_run, daemon=True).start()
