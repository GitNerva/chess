"""Present the release validator's results to the native panel."""
import os
import sys
from app import license_guard, license_status
from core import license
from core.i18n import translate

_PREVIEW_LIMIT = ('Предпросмотр из исходников не проверяет и не сохраняет лицензии. '
                  'Активируйте ключ в защищённой ChessAnalyzer.exe. '
                  'Для старого ключа на этом ПК обратитесь в поддержку с номером заказа.')
_PREVIEW_UNAVAILABLE = ('Не удалось прочитать код компьютера. Повторите проверку; '
                        'активация доступна в защищённой ChessAnalyzer.exe.')
_PREVIEW_EN = {
    _PREVIEW_LIMIT: ('Source preview cannot validate or save licenses. Activate your key in the protected '
                     'ChessAnalyzer.exe. For an existing key on this PC, contact support with your order number.'),
    _PREVIEW_UNAVAILABLE: ('Unable to read the device code. Retry the check; '
                           'activation is available in the protected ChessAnalyzer.exe.'),
}


def _signed_launcher():
    return bool(sys.flags.isolated and os.path.basename(sys.executable).lower() == 'chessanalyzer.exe')


def _preview_status():
    from preview_identity import machine_code
    code = machine_code()
    message = _PREVIEW_LIMIT if code else _PREVIEW_UNAVAILABLE
    return license.Status(False, code, message=message)


def view(status):
    reason = '' if status.ok or status.message == 'Программа не активирована' else status.message
    english = _PREVIEW_EN.get(reason) if not _signed_launcher() else None
    if english is None:
        english = translate(reason, 'en')
    return dict(code=status.code, ru=reason, en=english, valid=bool(status.ok),
                expiry=status.expiry.isoformat() if status.expiry is not None else None)


def current_status():
    if not _signed_launcher():
        return _preview_status() if os.environ.get('CHESS_GLASS_REQUIRE_LICENSE') == '1' else None
    if not license_guard():
        return license.Status(False, '', message='Файлы программы повреждены')
    status = license_status()
    if status is None:
        return license.Status(False, '', message='Protected license service unavailable')
    return status


def required(explicit=False):
    status = current_status()
    if explicit and status is None:
        status = _preview_status()
    return view(status) if status is not None and (explicit or not status.ok) else None


def submit(key):
    if not _signed_launcher():
        return dict(ok=False, activation=view(_preview_status()))
    if not license_guard():
        return dict(ok=False, activation=view(license.Status(False, license.machine_code(), message='Файлы программы повреждены')))
    result = license.activate(key.strip())
    if not result.ok:
        return dict(ok=False, activation=view(result))
    gate = required()
    return dict(ok=gate is None, activation=gate)
