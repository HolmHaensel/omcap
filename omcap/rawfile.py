"""Open a RAW file for developing; a damaged file is an ordinary ValueError."""
import contextlib


@contextlib.contextmanager
def open_raw(path):
    """rawpy.imread, but LibRaw's own errors (plain Exceptions) become ValueError, so that the page gets an
    answer and background jobs can report them. ImportError without rawpy, as before."""
    import rawpy
    try:
        with rawpy.imread(path) as raw:
            yield raw
    except (rawpy.LibRawError, rawpy.NotSupportedError) as e:
        text = e.args[0] if e.args else e
        raise ValueError("RAW file cannot be read, it may be damaged: %s"
                         % (text.decode("utf-8", "replace") if isinstance(text, bytes) else text)) from e
