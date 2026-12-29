#!/usr/bin/env python3
"""Resumo local do S21STORE1. Nenhuma linha original sai no relatório."""
import argparse
import re
import sys
from pathlib import Path

ROLES = {
    'ui': 'App Store',
    'service': 'Serviços da loja',
    'media': 'Mídia',
    'shared': 'Sessão compartilhada',
    'install': 'Instaladores',
}
LINE = re.compile(
    r'\bS21STORE1 (sample|final) n=([0-9]{1,10}) (ui|service|media|shared|install) '
    r'live=([01]) seen=([01]) try=([0-9]{1,10}) up=([0-9]{1,10}) '
    r'reject=([0-9]{1,10}) closeerr=([0-9]{1,10}) errno=([0-9]{1,10})\s*$')
# Darwin errno.h, not the host's os.strerror.
ERRORS = {13: 'acesso negado', 50: 'rede indisponível', 51: 'rede inacessível',
          54: 'conexão reiniciada', 60: 'tempo esgotado', 61: 'conexão recusada',
          65: 'destino inacessível'}


def report(lines):
    """Read a single boot. Never add samples or fill a partial frame from another tick."""
    frames = {}
    for line in lines:
        if 'S21STORE1 enabled interval=' in line:
            frames.clear()
        m = LINE.search(line)
        if not m:
            continue
        phase, tick, role, *fields = m.groups()
        values = tuple(map(int, fields))
        if max(int(tick), *values) > 0xffffffff:
            continue
        frames.setdefault((int(tick), phase == 'final'), {})[role] = values
    if not frames:
        return 'Sem amostra S21STORE1 válida. Confira o kernel, s21store=1 e sweetcputop diferente de zero.'
    complete = [k for k, v in frames.items() if len(v) == len(ROLES)]
    tick, final = key = max(complete or frames)
    frame = frames[key]
    out = ['S21STORE1 · leitura %d · %s' % (tick, 'recuperação' if final else 'amostra periódica')]
    if not complete or key < max(frames):
        out.append('Registro incompleto. Cada linha abaixo pertence à mesma leitura.')
    for role, label in ROLES.items():
        if role not in frame:
            out.append(label + ' sem registro')
            continue
        live, seen, tries, up, rejected, closed, last = frame[role]
        presence = 'presente' if live else 'visto antes' if seen else 'fora das amostras'
        out.append(f'{label} · {presence} · tentativas TCP {tries} · conexões {up} · '
                   f'erros iniciais {rejected} · erros ao fechar {closed}'
                   + (f' · errno {last} ({ERRORS.get(last, "Darwin")})' if last else ''))
    if not complete or tick == 0:
        out.append('Amostra insuficiente. Repita com a loja aberta por dois intervalos.')
        return '\n'.join(out)
    store = [frame['ui'], frame['service']]
    if any(row[3] for row in store):
        out.append('Houve conexão TCP da loja ou dos seus serviços. Compare a capa e a ficha do VLC no Safari.')
    elif any(row[4] or row[5] for row in store):
        out.append('Erro TCP observado. Confira o Wi-Fi e compare com a mesma ficha em outra rede.')
    elif any(row[2] for row in store):
        out.append('Houve tentativa sem conexão estabelecida observada. Confira a rede e a duração do teste.')
    elif frame['ui'][1]:
        out.append('A interface apareceu sem nova conexão TCP atribuída à loja. Teste a abertura direta da ficha.')
    else:
        out.append('A interface não apareceu nas amostras. Deixe a loja aberta por dois intervalos.')
    out.append('Totais desde a ativação. TCP não confirma TLS, conteúdo, login ou instalação. '
               'Sessões compartilhadas, conexões reutilizadas e QUIC limitam a atribuição.')
    return '\n'.join(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path, help='log de um boot do S21')
    args = parser.parse_args()
    try:
        with args.log.open(encoding='utf-8', errors='replace') as source:
            print(report(source))
    except OSError:
        sys.exit('Não foi possível ler o arquivo local.')
