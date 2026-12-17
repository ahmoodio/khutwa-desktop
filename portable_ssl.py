"""Use bundled CA roots on platforms without Python's system certificates."""
import ssl

def context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:return ssl.create_default_context()
