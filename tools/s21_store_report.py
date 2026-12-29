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


# A previous kernel can identify compositor work, but cannot tell us which
# request it came from. The log replays lines on the way to recovery.
XFER = re.compile(r'\bfb scaler xfer ([0-9]{1,10}) AppStore: [0-9]+ -> [0-9]+ (done|FAILED) \(')
CPU = re.compile(r'\bdvfs cputop: [0-9]+s total [0-9]+% \| .*?\bAppStore [0-9]+\b')


def report(lines):
    """Read a single boot. Never add samples or fill a partial frame from another tick."""
    frames = {}
    graphics = set()
    observed_cpu = False
    for line in lines:
        if 'S21STORE1 enabled interval=' in line:
            frames.clear()
            graphics.clear()
            observed_cpu = False
        transfer = XFER.search(line)
        if transfer:
            graphics.add(transfer.groups())
        if CPU.search(line):
            observed_cpu = True
        m = LINE.search(line)
        if not m:
            continue
        phase, tick, role, *fields = m.groups()
        values = tuple(map(int, fields))
        if max(int(tick), *values) > 0xffffffff:
            continue
        frames.setdefault((int(tick), phase == 'final'), {})[role] = values
    out = []
    if observed_cpu:
        out.append('O monitor de CPU registrou o processo AppStore.')
    if graphics:
        done = sum(result == 'done' for _, result in graphics)
        out.append(f'AppStore · conversões gráficas distintas concluídas {done} · falhas {len(graphics) - done}. '
                   'Esses dados não identificam a imagem nem comprovam que o catálogo carregou.')
    if not frames:
        out.append('Sem amostra S21STORE1 válida. Confira o kernel, s21store=1 e sweetcputop diferente de zero.')
        return '\n'.join(out)
    complete = [k for k, v in frames.items() if len(v) == len(ROLES)]
    tick, final = key = max(complete or frames)
    frame = frames[key]
    out.append('S21STORE1 · leitura %d · %s' % (tick, 'recuperação' if final else 'amostra periódica'))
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
    # A service may connect during boot. When possible, exclude those
    # counters by comparing against the last complete pre-UI snapshot.
    store = [frame['ui'], frame['service']]
    before = [k for k in complete if k < key and not frames[k]['ui'][1]]
    if before and frame['ui'][1]:
        start = max(before)
        delta = [[frame[role][i] - frames[start][role][i] for i in range(2, 6)]
                 for role in ('ui', 'service')]
        if min(min(row) for row in delta) < 0:
            out.append('Contadores recuaram. Confira se o arquivo contém um só boot.')
            return '\n'.join(out)
        tries, up, rejected, closed = map(sum, zip(*delta))
        out.append(f'Entre as leituras {start[0]} e {tick}, loja e serviços somaram '
                   f'{tries} tentativas TCP, {up} conexões, {rejected} erros iniciais e {closed} ao fechar.')
    else:
        out.append('Sem referência anterior à abertura. Os totais podem incluir atividade em segundo plano.')
        tries, up, rejected, closed = (sum(row[i] for row in store) for i in range(2, 6))
    if not frame['ui'][1]:
        out.append('A interface não apareceu nas amostras. Deixe a loja aberta por dois intervalos.')
    elif up:
        out.append('Houve conexão TCP da loja ou dos seus serviços. Compare a capa e a ficha do VLC no Safari.')
    elif rejected or closed:
        out.append('Erro TCP observado. Confira o Wi-Fi e compare com a mesma ficha em outra rede.')
    elif tries:
        out.append('Houve tentativa sem conexão estabelecida observada. Confira a rede e a duração do teste.')
    else:
        out.append('A interface apareceu sem nova conexão TCP atribuída à loja. Teste a abertura direta da ficha.')
    out.append('TCP não confirma TLS, conteúdo, login ou instalação. '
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
