from pathlib import Path
import ast
import re

p = Path(__file__).with_name('main.py')
text = p.read_text(encoding='utf-8')
ast.parse(text)

required = {
    'journalist disabled by default': r'ROLE_JOURNALIST\s*:\s*False',
    'night skip disabled by default': r'"skip_night"\s*:\s*False',
    'voting skip disabled by default': r'"skip_voting"\s*:\s*False',
    'personal winners support': r'personal_winners',
    'execution confirmation YES': r'confirm_exec:yes',
    'execution confirmation NO': r'confirm_exec:no',
    'shared documents state': r'documents_used',
    'shield one-use state': r'shield_used',
    'leave aliases': r'Command\("leave",\s*"quit",\s*"exit"\)',
    'cancel admin command': r'Command\("stop",\s*"cancel"\)',
    'commissioner section': r'Commissioner check|Комиссар',
    'journalist section': r'Journalist compares|Журналист',
    'hobo section': r'Hobo watches|Бомж',
    'hooker day block': r'hooked_day',
}

for name, pattern in required.items():
    if not re.search(pattern, text):
        raise SystemExit(f'FAIL: missing invariant: {name}')

forbidden = {
    'invented Lucky 50% RNG': r'random\.random\(\)\s*<\s*0\.5',
    'old active-role 99% RNG': r'random\.random\(\)\s*<\s*0\.99',
    'Mayor double vote': r'ROLE_MAYOR[^\n]{0,160}(?:2|double)',
    'premature Mafia chose-victim announcement': r'Мафия құрбанын таңдады',
}

for name, pattern in forbidden.items():
    if re.search(pattern, text, flags=re.IGNORECASE):
        raise SystemExit(f'FAIL: forbidden regression: {name}')

# Active role assignment must not include obsolete Mayor / Bodyguard in canonical carousel.
carousel = re.search(r'ROLE_CAROUSEL\s*=\s*\[(.*?)\]', text, flags=re.S)
if carousel:
    body = carousel.group(1)
    if 'ROLE_MAYOR' in body or 'ROLE_BODYGUARD' in body:
        raise SystemExit('FAIL: obsolete Mayor/Bodyguard returned to active role carousel')

# Callback payloads must carry game chat_id for private actions.
if "game['chat_id']" not in text and 'game["chat_id"]' not in text:
    raise SystemExit('FAIL: chat_id is not encoded in game callbacks')

print('TRUE_MAFIA_STATIC_AUDIT: OK')
