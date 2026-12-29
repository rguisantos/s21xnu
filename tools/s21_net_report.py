#!/usr/bin/env python3
"""Interpret the public network probe's numeric, allowlisted records only."""
import argparse
import re

TARGETS = ("control", "store", "search")
DNS = re.compile(r"^S21NET1 target=(control|store|search) dns=(-?\d{1,6}) v4=(\d{1,6}) v6=(\d{1,6}) reach=(-?\d{1,10})$")
HTTP = re.compile(r"^S21NET1 target=(control|store|search) http=(\d{1,3}) net=(-?\d{1,6}) bytes=(\d{1,6}) catalog=(-?\d{1,6})$")
TLS = {-1200, -1201, -1202, -1203, -1204, -1205, -1206}


def report(lines):
    dns, http = {}, {}
    started = ended = False
    for raw in lines:
        line = raw.strip()
        if line == "S21NET1 start":
            dns.clear()
            http.clear()
            started, ended = True, False
        if not started or ended:
            continue
        if line == "S21NET1 end":
            ended = True
        for pattern, records in ((DNS, dns), (HTTP, http)):
            found = pattern.fullmatch(line)
            if found:
                target, *values = found.groups()
                records[target] = tuple(map(int, values))
    out = []
    for name in TARGETS:
        d, h = dns.get(name), http.get(name)
        if d:
            rc, v4, v6, reach = d
            resolved = rc == 0 and v4+v6 > 0
            route = "desconhecida" if reach < 0 else "alcançável" if reach & 2 else "não alcançável"
            out.append(f"{name} · DNS {'OK' if resolved else 'falhou'} ({rc}; IPv4 {v4}, IPv6 {v6}) · rota {route}")
        else:
            out.append(f"{name} · DNS sem registro")
        if h:
            status, err, size, catalog = h
            out.append(f"{name} · HTTP {status or 'sem resposta'} · erro {err} · bytes {size}"
                       + (f" · resultados {catalog}" if name == "search" and catalog >= 0 else ""))
            if err in TLS:
                out.append(f"{name} · falha na camada TLS/certificado; não alterar a validação.")
            if d and not resolved and status and not err:
                out.append(f"{name} · HTTP respondeu apesar da falha DNS de getaddrinfo; investigar os dois caminhos.")
        else:
            out.append(f"{name} · HTTP sem registro")
    if not started or not ended or set(dns) != set(TARGETS) or set(http) != set(TARGETS):
        out.append("Coleta incompleta; não concluir diagnóstico.")
    elif http["search"][1] == 0 and 200 <= http["search"][0] < 300 and http["search"][3] > 0:
        out.append("A API pública retornou resultados no processo de teste. Investigar a loja nativa separadamente.")
    else:
        out.append("Nenhum resultado positivo confirmado da API pública neste teste.")
    out.append("Rota, DNS e HTTPS públicos não comprovam funcionamento da App Store, login ou instalação.")
    return "\n".join(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log")
    args = parser.parse_args()
    with open(args.log, encoding="utf-8", errors="replace") as source:
        print(report(source))
