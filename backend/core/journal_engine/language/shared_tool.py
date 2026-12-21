"""
One LanguageTool per language for the whole server process.

Creating it starts a Java server, which took about 2 s for every batch of the
document and left the Java engine cold for the checks that followed.
"""
import threading

_tools = {}
_lock = threading.Lock()


def get_language_tool(lang_code: str):
    import language_tool_python

    factory = language_tool_python.LanguageTool
    with _lock:
        key = (lang_code, factory)
        if key not in _tools:
            _tools[key] = factory(lang_code)
        return _tools[key]
