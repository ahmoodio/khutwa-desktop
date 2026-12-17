"""Optional OS keyring storage. Never write API keys to the portable folder."""
import hashlib
import sys
from pathlib import Path


def secret_api():
    try:
        import gi
        gi.require_version('Secret','1')
        from gi.repository import Secret
        return Secret
    except (ValueError,ImportError):return None


def attributes(profile):return {'profile':hashlib.sha256(str(Path(profile).resolve()).encode()).hexdigest()}


def schema(secret):
    return secret.Schema.new('local.om.StudyTimer.Gemini',secret.SchemaFlags.NONE,
                             {'profile':secret.SchemaAttributeType.STRING})


def native_keyring():
    # Only allow the OS-provided secure backends, never a plaintext plugin.
    if sys.platform not in ('win32','darwin'):return None
    try:
        import keyring
        backend=keyring.get_keyring()
        allowed={'keyring.backends.Windows','keyring.backends.macOS'}
        return keyring if type(backend).__module__ in allowed else None
    except (ImportError,RuntimeError):return None


def remember_key(profile,key):
    native=native_keyring()
    if native:
        native.set_password('Khutwa.Gemini',attributes(profile)['profile'],key);return
    secret=secret_api()
    if secret is None:raise ValueError('خزنة النظام غير متاحة؛ يبقى المفتاح في الذاكرة فقط.')
    if not secret.password_store_sync(schema(secret),attributes(profile),secret.COLLECTION_DEFAULT,
                                      'Khutwa Gemini API key',key,None):
        raise ValueError('تعذّر حفظ المفتاح في خزنة النظام.')


def recalled_key(profile):
    native=native_keyring()
    if native:return native.get_password('Khutwa.Gemini',attributes(profile)['profile']) or ''
    secret=secret_api()
    if secret is None:raise ValueError('خزنة النظام غير متاحة.')
    return secret.password_lookup_sync(schema(secret),attributes(profile),None) or ''


def forget_key(profile):
    native=native_keyring()
    if native:
        account=attributes(profile)['profile']
        if native.get_password('Khutwa.Gemini',account):native.delete_password('Khutwa.Gemini',account)
        return True
    secret=secret_api()
    if secret is None:raise ValueError('خزنة النظام غير متاحة.')
    return secret.password_clear_sync(schema(secret),attributes(profile),None)
