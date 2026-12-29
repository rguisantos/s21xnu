#!/usr/bin/env python3
"""Resumo local do S21STORE1/2. Nenhuma linha original sai no relatório."""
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
ROLES2 = dict(ROLES, product='Ficha remota / StoreKit')
LINE = re.compile(
    r'\bS21STORE([12]) (sample|final) n=([0-9]{1,10}) (ui|service|media|shared|install|product) '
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
PRODUCT_CPU = re.compile(r'\bdvfs cputop: [0-9]+s total [0-9]+% \| .*?\bappstorecomponen [0-9]+\b')
MEDIA_CPU = re.compile(r'\bdvfs cputop: [0-9]+s total [0-9]+% \| .*?\bamsengagementd [0-9]+\b')
# Only runtime records, not the /Applications inventory. Names in p_comm
# can be truncated to 16 chars; the haptic log has the full process name.
PRODUCT_UI = re.compile(r'\buser: haptic: S21HAP121 (StoreKitUIService|ProductPageExtension) _feedbackSupportLevel\b')
PRODUCT_EXIT = re.compile(r'\bcrash: ProductPageExten\[([0-9]+)\] #([0-9]+) sig ([0-9]+) exc ([0-9]+) code 0x([0-9a-fA-F]+) ns ([0-9]+) rc 0x([0-9a-fA-F]+)\b')
SAFARI_FORMAT = re.compile(r'\bfb scaler xfer ([0-9]{1,10}) MobileSafari: [0-9]+ -> [0-9]+ FAILED \(format BGRA\([^)]*\) -> 422f\([^)]*\) not handled\)')
WIFI_JOIN = re.compile(r'\bwifi: [0-9.]+ W6 PASS: joined \(')

SIGNAL = re.compile(r'\bS21STOREK final from=(runningboard|launchd|springboard|backboard|other) kill=([0-9]{1,10}) term=([0-9]{1,10})\s*$')
SIGNAL_GROUPS = ('runningboard', 'launchd', 'springboard', 'backboard', 'other')


def report(lines):
    """Read a single boot. Never add samples or fill a partial frame from another tick."""
    frames = {}
    version = None
    graphics = set()
    observed_cpu = product_cpu = media_cpu = wifi_join = False
    product_ui, product_exits, safari_formats = set(), set(), set()
    senders = {}
    for line in lines:
        if re.search(r'\bS21STORE[12] enabled interval=', line):
            version = None
            frames.clear()
            graphics.clear()
            observed_cpu = product_cpu = media_cpu = wifi_join = False
            product_ui.clear()
            product_exits.clear()
            safari_formats.clear()
            senders.clear()
        transfer = XFER.search(line)
        if transfer:
            graphics.add(transfer.groups())
        if CPU.search(line):
            observed_cpu = True
        product_cpu |= bool(PRODUCT_CPU.search(line))
        media_cpu |= bool(MEDIA_CPU.search(line))
        wifi_join |= bool(WIFI_JOIN.search(line))
        signal = PRODUCT_UI.search(line)
        if signal:
            product_ui.add(signal.group(1))
        signal = PRODUCT_EXIT.search(line)
        if signal:
            product_exits.add(signal.groups())
        signal = SAFARI_FORMAT.search(line)
        if signal:
            safari_formats.add(signal.group(1))
        sent = SIGNAL.search(line)
        if sent:
            sender, killed, terminated = sent.groups()
            values = (int(killed), int(terminated))
            if max(values) <= 0xffffffff:
                senders[sender] = values
        m = LINE.search(line)
        if not m:
            continue
        schema, phase, tick, role, *fields = m.groups()
        roles = ROLES2 if schema == '2' else ROLES
        if role not in roles:
            continue
        values = tuple(map(int, fields))
        if max(int(tick), *values) > 0xffffffff:
            continue
        if schema != version:
            frames.clear()  # never merge v1 and v2 frames
            version = schema
        frames.setdefault((int(tick), phase == 'final'), {})[role] = values
    out = []
    if observed_cpu:
        out.append('O monitor de CPU registrou o processo AppStore.')
    if product_cpu:
        out.append('O monitor de CPU registrou appstorecomponen (nome curto); não prova resposta do catálogo.')
    if media_cpu:
        out.append('O monitor de CPU registrou amsengagementd.')
    if product_ui:
        out.append('Atividade em: ' + ', '.join(sorted(product_ui)) + '. Não confirma que a ficha apareceu.')
    if product_exits:
        killed = sum(sig == '9' and exc == '0' and ns == '2' and int(rc, 16) == 9
                     for _, _, sig, exc, _, ns, rc in product_exits)
        out.append(f'ProductPageExtension · saídas anormais distintas {len(product_exits)} · '
                   f'SIGKILL com namespace de sinal {killed}. '
                   'Sem identificação do emissor ou motivo; encerramento pode ser normal no ciclo da interface.')
    if senders:
        out.append('S21STOREK · solicitações kill(2) direcionadas à ProductPageExtension, após autorização:')
        for group in SIGNAL_GROUPS:
            if group in senders:
                k, t = senders[group]
                out.append(f'{group} · SIGKILL {k} · SIGTERM {t}')
        if len(senders) != len(SIGNAL_GROUPS):
            out.append('S21STOREK incompleto; grupos ausentes são desconhecidos.')
        out.append('Não identifica qual sinal causou a saída; sinais de grupo, encerramento pelo kernel e outras APIs não são cobertos.')
    if wifi_join:
        out.append('Wi-Fi associou ao ponto de acesso. Não comprova DNS, TLS ou Internet.')
    if safari_formats:
        out.append(f'MobileSafari · conversões BGRA → 422f não suportadas {len(safari_formats)}. '
                   'Falha gráfica do Safari; relação com a ficha ou o catálogo não estabelecida.')
    if graphics:
        done = sum(result == 'done' for _, result in graphics)
        out.append(f'AppStore · conversões gráficas distintas concluídas {done} · falhas {len(graphics) - done}. '
                   'Esses dados não identificam a imagem nem comprovam que o catálogo carregou.')
    if not frames:
        out.append('Sem amostra S21STORE1/2 válida. Confira o kernel, s21store=1 e sweetcputop diferente de zero.')
        return '\n'.join(out)
    roles = ROLES2 if version == '2' else ROLES
    complete = [k for k, v in frames.items() if len(v) == len(roles)]
    tick, final = key = max(complete or frames)
    frame = frames[key]
    out.append('S21STORE%s · leitura %d · %s' % (version, tick, 'recuperação' if final else 'amostra periódica'))
    if not complete or key < max(frames):
        out.append('Registro incompleto. Cada linha abaixo pertence à mesma leitura.')
    for role, label in roles.items():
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
    visible_roles = ('ui', 'product') if version == '2' else ('ui',)
    store_roles = (*visible_roles, 'service')
    visible = any(frame[r][1] for r in visible_roles)
    store = [frame[r] for r in store_roles]
    before = [k for k in complete if k < key and not any(frames[k][r][1] for r in visible_roles)]
    if before and visible:
        start = max(before)
        delta = [[frame[role][i] - frames[start][role][i] for i in range(2, 6)]
                 for role in store_roles]
        if min(min(row) for row in delta) < 0:
            out.append('Contadores recuaram. Confira se o arquivo contém um só boot.')
            return '\n'.join(out)
        tries, up, rejected, closed = map(sum, zip(*delta))
        out.append(f'Entre as leituras {start[0]} e {tick}, loja e serviços somaram '
                   f'{tries} tentativas TCP, {up} conexões, {rejected} erros iniciais e {closed} ao fechar.')
    else:
        out.append('Sem referência anterior à abertura. Os totais podem incluir atividade em segundo plano.')
        tries, up, rejected, closed = (sum(row[i] for row in store) for i in range(2, 6))
    if not visible:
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
