# Teste de rede da App Store dentro do iOS (`s21net`)

Estado em 29/12/2026: **rodou no S21 Ultra (log 162). A rede está boa, e a App Store continua vazia.**

## Log 162

- Os três lugares responderam em 2,7 s: `example.com` 200, a página da loja 301 (um redirecionamento, que o teste não segue) e a busca da Apple 200, com 1 app.
- A App Store, aberta uns 14 minutos depois, continuou vazia (visto pelo Romário). Nenhum processo dela caiu. O `amsengagementd`, um serviço de mídia da Apple, chegou a 68% de um núcleo.
- O iOS começou em 1970: `clock=23` é o tempo desde que o kernel subiu. O kernel lê a data do chip, mas o `clock_initialize_calendar()` roda depois e a apaga. Como o HTTPS
  funcionou logo em seguida, o iOS deve ter acertado a data pela rede. Não se sabe se isso pesa na loja vazia.
- Erro nosso: a pausa de 15 s antes do teste durou 15 ms. Não muda o resultado, porque tudo respondeu. Já corrigido no código.

A App Store abre vazia. O `storeprobe` (PR 12, `tools/store-netprobe/storeprobe.m`, cópia idêntica à do commit `1cfafc0`) mede, de dentro do iOS, nomes,
rota e HTTPS para três lugares públicos. Faltava um jeito de rodá-lo no aparelho e trazer a saída para o log. É o que este ramo faz.

## Base

Ramo `claude/rede-loja-1`, sobre o commit `323868b` do `claude/calor-1`: o código do kernel do "Calor 4", o mais frio dos que já rodaram inteiros
(log 157). Os argumentos são os mesmos do Calor 4, mais `s21net`. O kit 5 do calor ainda não rodou, por isso não serve de base. A única diferença para o
Calor 4 é este teste.

## Caminho escolhido

| Caminho | Por que sim ou não |
|---|---|
| Um job novo no `launchd.plist` | Não. É um arquivo só, de 1,4 MB, com todos os serviços. Um erro nele impede o iOS de subir |
| Copiar pastas para a raiz do iOS | Não. Exige gravar a partição por fora, com risco para os dados |
| O kernel gravar os arquivos e um serviço do iOS iniciar o teste | **Sim.** As duas partes já funcionam neste aparelho: a saída de áudio (0264) e o `libs21eagl`/`libs21ci` (0175, 0197) |

1. Antes do `launchd`, com `s21net=1`, o kernel grava em `/usr/bin` o `storeprobe`, o `s21netrun` e a `libs21net.dylib`, e relê os três. Se um falhar,
   apaga os que gravou e não roda nada.
2. O primeiro destes serviços a subir recebe a `libs21net.dylib`: `dasd`, `lockdownd` ou `locationd`. O `bluetoothd` é a reserva, a partir de 40 s. Se em
   20 s o teste não disser nada, outro serviço tenta, três no total. O serviço continua o trabalho dele.
3. A biblioteca inicia o `s21netrun` numa sessão separada e termina. Ele passa para o usuário `mobile`, o da App Store, espera o Wi-Fi ter endereço (até
   4 minutos), espera mais 15 s e roda o `storeprobe`. Só se o site de controle não responder, repete uma vez, 60 s depois.
4. O que ele escreve em `/dev/null` e começa com `S21NET` vai para o log, e é repetido antes da volta à recovery, para não se perder.

`s21net=0` apaga os três arquivos e mais nada. Sem o argumento, nada disso roda, e os arquivos que ficaram na raiz não fazem nada.

Não grava endereço de rede, nome do Wi-Fi, conta ou conteúdo. Não toca na App Store, na ativação, na assinatura nem na proteção dos apps.

## Ler o log

`python3 tools/s21_net_report.py xnu-log-N.txt` (o leitor da PR 12) resume as linhas `S21NET1`.

| Linha | Quer dizer |
|---|---|
| `S21NETK installed` | Os arquivos estão no lugar |
| `S21NETK dasd (pid N) starts it, 1 of 3` | O serviço que recebeu o teste |
| `S21NETRUN1 start uid=501` | O teste está rodando como `mobile` |
| `S21NETRUN1 wifi v4=1` | O Wi-Fi tinha endereço. `v4=0 v6=0`: não tinha, e o teste rodou assim mesmo |
| `S21NETRUN1 clock=N` | O relógio do iOS, em segundos desde 1970. Data errada quebra o HTTPS |
| `S21NET1 target=T dns=0 v4=N` | O nome foi achado. Outro número em `dns` é falha |
| `S21NET1 target=T http=200 net=0` | Houve resposta. `net` negativo é o erro: -1003 nome, -1009 sem rede, -1001 demora, -1200 a -1206 certificado |
| `S21NET1 target=search ... catalog=1` | A busca pública da Apple devolveu um app |
| `S21NETRUN1 round=1 exit=0 signal=0` | Terminou sem cair |

| Resultado | Próximo passo |
|---|---|
| Os três respondem | A rede serve a um programa comum. Olhar os serviços e a tela da loja (`S21STOREK`, PR 12) |
| Só o controle responde | A falha está no caminho até a Apple |
| `dns` falha e `http` responde | Dois caminhos de nome diferentes: olhar o `mDNSResponder` |
| Erro de certificado | Olhar o `clock` |
| Nenhum responde | Rede primeiro, loja depois |
| Há `installed` e não há `S21NETRUN1` | Nenhum serviço iniciou o teste. Olhar as linhas `starts it` e `crash:` |

Uma resposta boa não prova que a App Store usa o mesmo caminho: ela fala com outros servidores e tem serviços próprios.

## Compilação

Run 52635445995, 29/12/2026: kernel SHA-256 `b894b560724e0a8841339200964358dfe1860e06c3bc48b45955ccb49ca945dc`, com o `storeprobe`
`c1c267586e32e72cf20062733bcdeccaa5fb6d62926d53cadd7bbe1904bd15c9`.

Pacote `rede-loja-1.zip`: SHA-256 `7279cba3e798ac4cad5f454cd3bfa4aab338bfff13559173fc4e866766ab9e34`.

## Testes no computador

- `tools/test_net_probe.py`: o código do kernel sobre uma raiz de mentira (instalar, repetir, apagar, falhas de gravação, escolha do serviço, filtro das linhas) e os dois
  programas de verdade com um `storeprobe` de mentira.
- `tools/test_pack_net.py KIT128.zip`: o empacotador, com um kernel de mentira.
- O `storeprobe` de verdade só compila num Mac: o CI o compila e o põe no kernel na mesma rodada (`0295`, feito por `tools/net_blob.py`, nunca no git).
