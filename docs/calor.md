# Menos calor no iOS do S21 Ultra (`s21cool`)

Estado em 29/12/2026, parado e em uso: kit 1 (log 154) 5,5 W; kit 2 (155) 4,1 W e 77 °C; kit 3 (156) 3,7 W e 69 °C, em uso 4,6 W; kit 4 (157) 3,3 W e 62 °C, em uso 4,7 W e 79 °C; kit 5 (161) **2,8 W** e **52 °C**, em uso **3,8 W** e **62 °C**. O kit 6 ainda não rodou. Ramo `claude/calor-1`, sobre `claude/audio-mudo` (217db2f), patch `0280`.

## Kit 6: desenhar custa menos

O log 161 diz `gpucomp: copy4 0 jobs` e `job 10954 us`: cada imagem nova ocupava a GPU inteira por 10 ms só para ser copiada para o buffer da tela, e
o `backboardd` aparecia em 44 % de um núcleo. O código explica os dois:

| O quê | Causa | Mudança (`s21gpu`) |
|---|---|---|
| Cópia lenta | A imagem tem 1125 pontos de largura, que não é múltiplo de 4, e a cópia de 4 em 4 nunca servia | Bit 1: copia 1128. Os 3 a mais caem na sobra de cada linha (4608 bytes para 4500), que a tela não lê |
| Processador em giro | A espera pela GPU era um laço de leitura de até 30 ms | Bit 2: depois de 60 µs, dorme até a interrupção da GPU (SPI 339); acorda a cada 2 ms se ela não vier |
| GPU sempre ligada | Os 14 núcleos ficavam com energia desde o início. Parado, a GPU era a parte mais quente (55 °C contra 52) | Bit 4: desligam 3 ms depois do último trabalho, com os caches gravados antes, e voltam antes do próximo |

**Repouso profundo.** O `CPU_SUSPEND` era pedido por `hvc`; a device tree da Samsung diz `smc`. Por `hvc` a resposta era 0 em uns 10 µs e nenhum núcleo
perdeu a energia. Que o hipervisor ignore o pedido é dedução. O kit 6 pede por `smc` (`s21c2smc=0` volta ao `hvc`) e escreve no log o que cada caminho responde.

O kit 6 leva também o `0290` (conversor de imagem do Safari, passou no log 159, `docs/conversor-422.md`), que não mexe em nada das fases.

Fases: `as kit 5`, `lighter drawing`, `GPU rests`, `dark` (tela no mínimo, só na fase) e, com `s21c2`, `X1 rests deep`, `A78s too`, `A55s too`.

Riscos: imagem errada ou faixa na borda direita (cópia), engasgo (espera), GPU que não volta (o driver reinicia a GPU e desiste do bit 4).

## Log 161: o kit 5 no aparelho, sem cabo (29/12/2026, "Calor 5, repouso profundo")

Observado. Mais de 522 s, sem travar ("rodou normal", dito por Romário). Sem cabo, bateria em 18 % perto do fim.

| Fase | Potência | Núcleos grandes | Quadros enviados em 22 s |
|---|---|---|---|
| `as kit 4` | 3287 mW | 55 °C | 2669 (121 por segundo) |
| `panel rests` | 2902 mW | 53 °C | 1034 |
| `slow bus` | 2808 mW | 52 °C | 1025 |
| `memory 421` | 2802 mW | 52 °C | 1032 |
| `X1 rests deep` | 2833 mW | 52 °C | 1034 |
| `A78s too` | 2854 mW | 52 °C | 1030 |
| `A55s too` (tocada, não vale) | 4081 mW | 55 °C | 1396 |

- A tela reenviada sem parar custava uns 0,4 W, o barramento 0,1 W. A memória a 421 MHz não muda nada: fica em 676.
- Em uso, 322 a 522 s, 21 leituras: média de 3,78 W, 62 °C, pico de 73. O kit 4 (log 157): 4,67 W, 79 °C, pico de 86. O uso não foi idêntico, e este teste começou mais frio.
- Repouso profundo: `back` 0 em todos os núcleos, milhares de chamadas, todas com resposta 0. O `CPU_INFORM` do kit 5 não bastou.
- Dois apps caíram perto dos 311 s, `FitnessWidget` (tempo esgotado aos 30 s) e `MediaRemoteUI`. Relação com o kit desconhecida.

## Log 160: o kit 5 no aparelho, com o cabo ligado (29/12/2026, "Calor 5")

Observado. Rodou 501 s sem travar, com a tela normal (dito por Romário). **Mas o cabo ficou ligado o tempo todo** (entrada de energia desde os 17 s, bateria em 14 %).

- As fases não rodaram (`no phases: touched or plugged`), e a potência não se mede com o carregador. As mudanças do kit 5 ligaram juntas aos 240 s.
- Parado, 60 a 165 s, antes das mudanças: 54 °C. Em uso, 281 a 505 s, depois delas: média de 72 °C, pico de 81. Os logs 157 e 158 deram 60 a 62 °C e 78 °C, pico de 86.
  A diferença de 6 a 8 °C já existia antes das mudanças, e o uso foi mais leve. **Não prova ganho.**
- O contador de sinais do painel caiu até 106 por segundo em alguns trechos; nos logs 157 e 158 nunca saiu de 120,3 a 120,7. Que seja a tela descansando é dedução.
- `gating`: as onze partes lidas já param o próprio relógio quando paradas. Essa hipótese sai da lista.
- `buses MHz`: barramento em 400 MHz e controlador de tela em 663, deixados pelo bootloader.

## Log 158: o repouso profundo no aparelho (29/12/2026)

Observado. Rodou normal, sem travar nem voltar sozinho (dito por Romário). Nenhum núcleo perdido, e o log termina depois de 381 s.

| Trecho | Potência média | Processador |
|---|---|---|
| `as kit 3` (Tela de Início, 10 imagens/s) | 3333 mW | 60 °C |
| `coreduetd capped` | 3252 mW | 58 °C |
| `X1 rests deep`, `A78s too`, `A55s too` | tocadas, não valem | |
| Em uso, 200 a 371 s | 5503 mW | 78 °C, pico 86 |

- **Nenhum núcleo perdeu a energia.** Foram mais de 21 mil pedidos, e todos voltaram na hora com resposta 0 (`0/9816 9816`). O repouso profundo não chegou a acontecer.
- Causa, no código da Samsung: antes do `CPU_SUSPEND` ela escreve 1 (C2) no `CPU_INFORM` do núcleo (`pmucal_cpu_disable`, PMU `0x15860860` + 4 por núcleo). Eu tinha
  deixado de fora. Com 0, que quer dizer só parar o relógio, o firmware devolve o pedido. Que isso baste é dedução, até rodar.
- O limite do `coreduetd` poupou uns 0,1 W na Tela de Início.
- O uso foi mais pesado que no log 157 (umas 90 imagens por segundo): os 5,5 W não se comparam com os 4,7 de lá.

## Log 157: o kit 4 no aparelho (29/12/2026, "Calor 4", sem repouso profundo)

Observado. Não travou nem engasgou (dito por Romário).

| Trecho | Potência média | Processador |
|---|---|---|
| `as kit 3` (tela bloqueada, 0 imagens) | 3273 mW | 61 °C |
| `coreduetd capped` (tocada no meio, não vale) | 3783 mW; as leituras de antes do toque, 2954 e 3059 | 62 °C |
| Tela de Início parada, 200 a 335 s | 3262 mW | 62 °C |
| Em uso, 350 a 522 s | 4745 mW | 81 °C, pico 86 |

- Em uso, igual ao kit 3 (4633 mW, 82 °C). A memória agora chega a 676 MHz, e os núcleos grandes contam 532 MHz de verdade.
- O `coreduetd` repete a mesma consulta sobre dados que não mudam: umas 15 voltas por segundo sem limite, 2,4 com ele. Quem pede não se sabe.
- Na Tela de Início saem umas 12 imagens por segundo sem ninguém tocar. Que seja o ícone do Relógio, como no Pixel 5, é dedução.
- Com os oito núcleos quase parados ainda saem 3 W, e o processador fica a 60 °C.

## Kit 5: a tela só é enviada quando muda

**Achado no código e nos logs.** O bootloader deixa o controlador de tela (DECON) com o disparo por hardware aberto. A cada sinal do painel, 120 por segundo, ele
lê 1440 x 3200 pontos da memória e envia tudo de novo, mesmo sem imagem nova. O log 157 tem 0 imagens na tela bloqueada e 120,5 sinais por segundo. Nos 20
registros de `GLOBAL_CON` dos logs, havia envio em andamento em 15 (lidos logo depois de uma cópia, então isso não diz a média). O painel tem memória própria e não precisa disso: o driver da Samsung fecha o disparo depois
de cada quadro (`decon_reg_set_trigger`). Quanto isso gasta ainda não foi medido.

| Mudança | Argumento | Como |
|---|---|---|
| A tela descansa | `s21panel=1` | O disparo abre antes de copiar uma imagem e fecha 25 ms depois (três sinais). Uma vez por segundo abre de qualquer jeito |
| Barramento segue a memória | `s21int=200000` | Nunca era ajustado. 200 MHz quando a memória está no mínimo, a velocidade do bootloader quando algo pede mais. A Samsung pede 200 com a tela ligada, 400 a 1440 x 3200 e 120 Hz; a conta de banda dela dá 108 para uma camada |
| Repouso profundo, corrigido | `s21c2=254`, só no segundo item | O aviso `CPU_INFORM` que faltava (log 158) |
| Memória a 421 MHz | só na fase | O mínimo do Android. Medida por 30 s e desfeita |

Fases a partir de 100 s: `as kit 4`, `panel rests`, `slow bus`, `memory 421` e, com `s21c2`, as do repouso profundo. Cada linha traz as imagens desenhadas e os
quadros que o DECON enviou (`pictures, sent`), pelo contador dele. `buses MHz` lê as velocidades nos registros do relógio, e `gating` diz se os blocos param o
próprio relógio quando parados (só leitura).

Riscos: tela parada numa imagem antiga por até 1 s, tremulação, travar ao ler um bloco de relógio ou ao baixar o barramento. Nada fica gravado.

## Log 156: o kit 3 no aparelho (29/12/2026)

Observado, sem travar. Relato de uso: a tela não piscou, a rolagem não travou e o Wi-Fi não caiu.

| Fase | Potência média | Processador |
|---|---|---|
| `as kit 2` | 4114 mW | 72 °C |
| `cache follows` | 3703 mW | 70 °C |
| `memory low` | 3677 mW | 69 °C |
| `wifi rests` | 3657 mW | 69 °C |
| Parado, depois (240 a 300 s) | 3701 mW | 69 °C |
| Em uso (320 a 520 s) | 4614 mW | 80 a 84 °C, pico de 89 °C no sensor mais quente |

- Primeiro minuto: 4,9 W em média e até 82 °C (kit 2: 6,3 W e 87 °C).
- O ganho do cache pode ter parte do início ainda acabando: os A55 estavam mais ocupados na primeira fase.
- **A memória não passou de 1352 para 676 MHz.** O `coreduetd` (82 % de um núcleo) mantém um A55 cheio, e a regra do kit 3 pedia 1352 com qualquer núcleo cheio.
- O descanso do Wi-Fi funcionou, sem ganho que se veja (20 mW).
- **A leitura das velocidades não serve para os núcleos nem para o cache**: o controlador responde o valor do bootloader (`cl1 2080000->1040000` nos logs
  antigos, com 2075 MHz contados). Vale para a memória e a GPU. Se os 533 MHz valem, o kit 4 conta.
- Em uso, cerca de 240 % de processador: `coreduetd` 82, `backboardd` 45, `mediaserverd` 29, kernel 28, WebKit uns 25.

## Kit 4

| Mudança | Argumento | Como |
|---|---|---|
| Limite do `coreduetd` | `s21cap=20` | No máximo 20 % de um núcleo, pelo limite de processo que o XNU já tem. As threads esperam na volta ao modo usuário, sem trava do kernel |
| Memória | nada novo | Só os núcleos grandes cheios pedem 1352 MHz |
| Diagnóstico | nada novo | `fb   cool: stream`: nome e tamanho dos arquivos do Biome abertos por `coreduetd` e `biomed`. `fb   cool: disk`: quanto cada um lê e grava, uma vez por minuto |
| Chamadas ao kernel | nada novo | `fb   cool: calls`: as chamadas de sistema do `coreduetd` por número, erro (`e`) e comando (`/`), as dez mais pedidas de cada minuto. Uma falha nova diz sobre qual arquivo foi, até 12 vezes |
| Telas desenhadas | nada novo | Cada fase diz quantas imagens foram ao painel. Parado, devia ser quase nenhuma |
| Repouso profundo | `s21c2=254` | `osfmk/arm64/s21_c2.c`, só no segundo item do pacote |

**Repouso profundo.** Até aqui, um núcleo parado só para o relógio (WFI). O Android da Samsung tira a energia dele (`c2`, PSCI `CPU_SUSPEND` 0x10000). O kit faz o
mesmo quando o próximo prazo está a mais de 4 ms: arma o temporizador do SoC (MCT, sempre ligado), avisa o controlador de energia (`PMU_INTR_GEN`) e chama o
hypervisor. A volta usa a entrada do `CPU_ON` e o caminho da própria Apple (`resume_idle_cpu`, `arm_init_idle_cpu`). O núcleo 0 nunca vai. Três recusas seguidas, e
aquele núcleo fica com o WFI. Antes de tudo, o kernel confere o temporizador e a entrada; se algo não bate, nada dorme.

Uma segunda leitura do código (29/12) achou, e foi corrigido antes de compilar: interrupções do temporizador não preparadas no GIC antes do teste dele, o bit 14
partilhado pelos núcleos 6 e 7 (a tabela da Samsung, lida de novo, não limpa nada ali), três corridas de memória, e um giro sem fim se o firmware
respondesse sem dormir. Fica para depois: `pe_init_fiq()` inteiro a cada volta é mais do que o preciso.

Uma terceira leitura (29/12, do mesmo revisor) confirmou as correções acima e trouxe oito achados. Conferidos no código:

| Achado | O que foi feito |
|---|---|
| Interrupção que chega logo antes de dormir pode ter o aviso apagado no controlador de energia (espera de até 1 s) | Corrigido: o núcleo confere `cpu_signal`, `ISR_EL1` e `ICC_HPPIR1_EL1` depois do aviso, e desiste. O log conta as desistências (`called`) |
| O firmware pode voltar sem dormir com o GIC do núcleo fechado (suposição) | Corrigido por garantia: `pe_init_fiq()` também nesse caminho |
| O limite do `coreduetd` para todas as threads dele por até 160 ms, mesmo com alguém à espera | Janela de 200 para 50 ms: a pausa cai para uns 40 ms. Um engasgo da tela continua possível, e o teste mostra |
| `cm_streams()` pedia o tamanho de todo arquivo aberto e podia atrasar um `close()` | Corrigido: solta o descritor logo, e só pergunta o tamanho dos arquivos do Biome |
| Pedido de clock sem resposta contava como feito | Corrigido: sem resposta do cache ou da memória, nenhum núcleo sobe naquele tique; sem resposta de um núcleo, vale o clock mais alto dos dois, e o pedido se repete. Depois de 50 seguidas sem resposta, volta a valer como antes |
| Memória presa em baixo com `s21mif=0` pedido depois | Corrigido (nenhum kit faz isso) |
| Memória antes do cache na subida | Feito: sobe a memória, o cache, os núcleos; desce ao contrário |
| `GICR_WAKER` com só um dos dois bits | Não se aplica: com dois estados de segurança, esse registro lê zero e ignora escrita do lado do iOS |
| Cache para em 1586 MHz com `sweetgovturbo=1` | Fica: é o clock em que o bootloader deixa o cache, o mesmo de todos os kits anteriores, e o kit não sobe clock |

**O que veio do port do Pixel 5** (NamiOS, github.com/DenialOfGravity/NamiOS, commit acc6719, licença MIT; só leitura, nenhum código copiado). Lá, no iOS 27:
- Os serviços da Apple giravam depois de ligar porque o kernel respondia errado ou não respondia: 23.544 erros `ENOTTY` do `nsurlsessiond` num `fsctl` do APFS,
  2.510 do `dasd` pela falta de `VirtualTemperature` na bateria (tarefa `USR-18`). Corrigido o kernel, `nsurlsessiond` caiu 72 %. Se o `coreduetd` daqui gira
  pelo mesmo tipo de motivo é uma suposição: a linha `calls` serve para confirmar ou descartar.
- O ícone do Relógio redesenhava a tela a 11 Hz e segurava os relógios altos (`power` L1): de 58 a 61 °C para 46 °C. A contagem de imagens por fase mostra se
  isso acontece aqui. No log 156, parado, a GPU ficou em 130 MHz, o que fala contra.
- O repouso dos núcleos deles segue o mesmo caminho do nosso (`CPU_SUSPEND`, temporizador que não dorme, volta por `resume_idle_cpu`) e roda há dias: 516 mil
  voltas num registro deles. É outro chip: vale como sinal de que o caminho do XNU serve, não como prova para o Exynos.
- Para depois: sono do sistema inteiro com a tela apagada, que lá já funciona.

Dedução, não medida: pelas contas da árvore de dispositivos, a fuga dos oito núcleos é de uns 0,6 W.

Fases, a partir de 100 s: `as kit 3`, `coreduetd capped` e, no segundo item, `X1 rests deep`, `A78s too` e `A55s too`. Um núcleo que não volta em 3 s além do
prazo termina o teste na recovery, com o log.

## Log 155: o kit 2 no aparelho (29/12/2026)

Observado, com o aparelho parado, sem travar. Os 19 blocos desligaram e nenhum recusou:

| Fase | Potência média |
|---|---|
| `idle 1` / `idle 2` | 4706 / 4707 mW |
| `npu off` | 4719 mW |
| `camera off` | 4604 mW |
| `codec off` | 4523 mW |
| `dark` / `bright` | 4369 / 4600 mW |
| `memory` (1352 MHz) | 4099 mW |

- Depois das fases, 3,9 a 4,3 W e 76 a 78 °C no processador.
- A memória foi o maior ganho (uns 0,5 W); os blocos, uns 0,2 W juntos.
- O ponto de partida já era 0,8 W menor que no log 154. O `coreduetd` foi para os A55 (limite de prioridade 37); que o ganho venha daí é dedução.
- O primeiro minuto continuou a 85 a 87 °C, com 6,4 a 7,3 W.
- `S21HOT126 cl1 asked 533 MHz, now 1040 MHz`: a leitura vem logo depois do pedido. Se os 533 MHz valem mesmo, ainda não se sabe.

## Kit 3

| Mudança | Argumento | Como |
|---|---|---|
| Blocos desligados 20 s depois do início | `s21pd=7` | Como no kit 2, sem esperar as fases |
| Cache dos núcleos (DSU) segue o uso | `s21dsu=1` (padrão) | Estava fixo em 1586 MHz. Usa o mínimo das tabelas `dm-table@0000` a `0002`, nunca acima de 1586 |
| Memória segue o uso | `s21mif=676000` | Piso de 676 MHz; 1352 com núcleo cheio, 2028 com toque, mais com GPU e núcleos altos (`dm-table@0004` e `0005`), até 3172 |
| Wi-Fi descansa entre os sinais do roteador | `s21wifips=1` | `WLC_SET_PM 2`, só com a rede conectada. O `0160` tinha desligado isso porque o kit 24 perdia a rede. Se cair, desiste até reiniciar |

Memória e cache sobem antes dos núcleos e descem 500 ms depois do último pedido. A GPU não tem tabela nossa da Samsung para a memória: os degraus dela são escolha nossa.

Fases (`s21coolab=1`), a partir de 100 s, 30 s cada, cada uma soma uma mudança e deixa ligada: `as kit 2`, `cache follows`, `memory low`, `wifi rests`. Depois
vem o uso normal, com a linha de 10 em 10 s. Entre as fases, `real MHz` traz as velocidades que o controlador diz ter, ao lado das pedidas.

Riscos: travar, tela piscando por falta de memória, rede perdida.

## Log 154: o kit 1 no aparelho (29/12/2026, 09:33)

Observado, com o aparelho parado:

| Fase | Potência média | Processador |
|---|---|---|
| `before` (0280 desligado) | 5674 mW | 87 °C |
| `fixed` | 5495 mW | 87 °C |
| `dark` (tocada no meio, não vale) | 5395 mW; as leituras de antes do toque, 4974 e 4999 | 87 °C |
| `fixed again` | 5590 mW | 89 °C |

- A correção poupou 0,1 a 0,2 W, quase o tamanho da variação entre duas fases iguais. A temperatura não caiu: 89 a 92 °C parado, 93 °C no fim.
- Nem a 533 MHz, no passo 5 (391 a 422 s), a potência caiu: 5,4 a 5,8 W. O processador não é a maior parte.
- Tela: cerca de 0,5 W (dedução, pelas duas leituras de antes do toque).
- `blocks on` traz os 27 domínios lidos, e `blocks off`, nenhum: câmera, NPU, visão, decodificador, áudio e USB, todos ligados desde o bootloader.
- Logo que o kernel sobe, com o processador a 42 a 50 °C, saem 2,1 a 2,4 W (logs 142 e 153). O resto aparece com o iOS rodando e o chip quente.
- `coreduetd` gira em prioridade 37, lendo o `BiomeStreams`. O limite do 0280 era 31, e ele ficou nos núcleos grandes.

## Kit 2 (`s21pd`, `bsd/dev/s21_cool_pd.c`)

| Bit | Desliga |
|---|---|
| 1 | NPU (`npu10`, `npu01`, `npu00`, `npus`) e visão (`vpd1`, `vpd0`, `vpc`) |
| 2 | Câmera (`yuvpp`, `mcsc`, `dns`, `itp`, `taa`, `csis`, `mcfp1`, `mcfp0`, `lme`) |
| 4 | Decodificador (`mfc1`, `mfc0`) e memória a memória (`m2m`) |

- Ordem do kernel da Samsung: filho antes do pai, aviso ao EL3 (SMC `0x82000410`), estado da S2MPU guardado (HVC `0xC6000108`), controlador de relógio
  do bloco, `CONFIGURATION` no PMU, espera do `STATUS`. Se um bloco recusa, volta a ligado e nada mais é tentado.
- Um bloco desligado só volta no próximo reinício. **Kits de câmera e de vídeo pelo chip não podem ligar o bit deles.**
- Enquanto um passo roda, um relógio em outro núcleo reinicia na recovery se ele travar por 15 a 20 s, e o log fica. Não foi provado no aparelho.
- Ficam ligados: tela, USB, áudio, GPU, `ssp` (segurança) e `vts`.
- Fases do `s21coolab=1` no kit 2: `idle 1`, `idle 2`, `npu off`, `camera off`, `codec off`, `dark`, `bright` e `memory`. Cerca de 4 minutos, a partir dos 150 s.
- Os serviços da lista (mais o `amsengagementd`) vão para os núcleos pequenos até a prioridade 37.

## O que os logs 131 a 152 mostram

Observado:

- Início frio, 40 a 62 °C no processador. Chega a 78 °C em cerca de 20 s e a 82 a 92 °C dentro de um minuto.
- Nos primeiros 60 a 90 s os quatro núcleos grandes ficam cheios (`cputop` 370 a 399 %), e os quatro pequenos, parados: o `0138` recomenda só os grandes.
- `trustd` (cerca de 60 % de um núcleo) e `accessoryupdaterd` (38 %) rodam sem parar nos primeiros 100 a 150 s.
- Do log 142 em diante o `coreduetd` não para mais (cerca de 80 % de um núcleo), junto com o `biomed` (15 %). Nos logs 131 a 141 isso não aparecia. A causa
  não está nos logs.
- Potência que sai da bateria: 5,3 a 7,4 W com 372 a 399 % de uso, e ainda 5,2 a 5,6 W com 133 a 136 %. Parado na tela bloqueada (log 143): 131 a 136 %, 86 a 88 °C.

Conclusão: tirar quase três núcleos de trabalho poupou só 10 a 15 %. **Cerca de 4,5 a 5 W não dependem do uso do processador.**

| Hipótese | Resultado |
|---|---|
| Núcleos sem repouso profundo | Confirmada no código: só existe WFI, nenhum núcleo ou grupo é desligado (a Samsung desliga). O peso não foi medido |
| Velocidade fixa | Descartada para processador e GPU (variam). Confirmada para a memória: 3172 MHz desde o bootloader; a Samsung desce até 421 |
| Tela desenhada pelo processador | Descartada: a GPU desenha, e o `backboardd` parado usa cerca de 6 % |
| Serviço em laço | Confirmada: `coreduetd` e `biomed` sempre, `accessoryupdaterd` e `trustd` no início. Não é a maior parte |
| Tela no brilho máximo | Descartada: 297 de 500 nits. O consumo da tela não foi medido |

Os logs não separam os suspeitos da parte fixa (memória, núcleos sem repouso, tela a 120 Hz, blocos do chip ligados sem uso, Wi-Fi sem economia). O kit mede.

A temperatura da bateria nos logs é a última que o Android gravou e não muda durante o iOS. Não serve para comparar. As do processador e a do carregador valem.

## O que o `0280` faz

1. **Serviços de fundo nos núcleos pequenos.** Threads de prioridade utilitária ou menor, e uma lista de serviços até a prioridade padrão, ficam presas a um A55.
   Voltam aos grandes assim que a prioridade sobe. Pela tabela da Samsung, na mesma velocidade e tensão o A55 gasta 89, o A78 513 e o X1 757.
2. **533 MHz como piso dos núcleos grandes** (era 1040), e no máximo 1456 MHz sem toque há 3 s. Com toque, as velocidades são as de antes.
3. **O X1 descansa** do passo 2 (82 °C) em diante.
4. **Medição**: linhas `crash:cool` a cada 10 s, onde está um serviço que não para, e quais blocos do chip estão ligados (só leitura).
5. **Memória e cache que seguem o uso**, blocos desligados e Wi-Fi em descanso: ver Kit 3.

Nenhuma tensão é escrita e nenhuma velocidade sobe. Os passos de temperatura, os limites de 90 e 95 °C e o reinício em 105 °C não mudaram.

| Argumento | O que faz |
|---|---|
| `s21cool=1` | Tudo de 1 a 3 (padrão). `0` desliga; bit 0 = núcleos pequenos, bit 1 = descanso do X1 |
| `s21coolmon=0` | Sem as linhas de medição |
| `s21coolab=1` | As fases abaixo |
| `s21mif=<kHz>` | Piso da memória, 676000 a 3172000. Desligado por padrão |
| `s21dsu=0` | O cache fica em 1586 MHz |
| `s21pd=<bits>` | Blocos desligados (kit 2). Desligado por padrão |
| `s21wifips=1` | O Wi-Fi descansa. Desligado por padrão |
| `s21cap=<%>` | Limite do `coreduetd`. Desligado por padrão |
| `s21panel=1` | A tela só é enviada quando muda. Desligado por padrão |
| `s21int=<kHz>` | Barramento, 200000 a 800000, com a memória no mínimo. Desligado por padrão |
| `s21gpu=<bits>` | 1 cópia de 4 em 4, 2 espera dormindo, 4 GPU desligada entre trabalhos. Desligado por padrão |
| `s21c2smc=0` | O repouso profundo pede por `hvc`, como no kit 5 |
| `s21c2=<máscara>` | Núcleos que perdem a energia parados. Desligado por padrão |

### Fases do kit 1

Começam 150 s depois do início, sem cabo e sem toque há 20 s. Cada uma dura 30 s e dá a potência média de 22 leituras:

| Fase | Muda | Diz |
|---|---|---|
| `before` | Tudo do 0280 desligado | O ponto de partida, no mesmo boot |
| `fixed` | 0280 ligado | Quanto a correção poupa |
| `dark` | Tela no nível mínimo | Quanto a tela gasta |
| `fixed again` | Volta | Se houve deriva |
| `memory` | Memória na velocidade de `s21mif`, e fica | Quanto a memória gasta |

`TOUCHED` ou `PLUGGED` no fim da linha: a fase não vale.

## Testar

`python3 tools/pack_calor.py kit128.zip kernel-RUN.zip calor-6.zip` monta o pacote do app: "Calor 6", "Calor 6, repouso profundo" e "Kit 128
(voltar)". Os passos estão no LEIA-ME do pacote. Nada fica gravado no iOS.

Riscos: travar ou reiniciar quando um bloco é desligado, ou na troca de velocidade da memória.

Este kit não tem o som no alto-falante nem o vídeo pelo chip. Juntam-se depois, se ele passar.

## Depois, conforme a medição

Desligar também o grupo inteiro de núcleos, tela a 60 Hz, controlador de tela abaixo de 663 MHz, mostrar a imagem sem copiar, `mediaserverd` com a saída muda.

## Conferido só no computador

`tools/test_calor.py`: a parte do escalonador contra um escalonador de mentira (contagem do clutch, prioridades, X1), as velocidades em cada passo de temperatura
e a ordem das fases. Diz que o código faz o que está escrito aqui, não que o aparelho concorda.

Kernel compilado em 29/12/2026 na run 52456454017 (e3ed11a): SHA-256 `77e3e3b81853adafe7c08ee548f3043660503f2c36e4d1972f00d6bd45faa167`.

**Troca de texto no pacote.** Esse kernel começava as linhas com `dvfs cool:`. Nos logs 143 e 147, o espaço das linhas `dvfs` enche com as do Wi-Fi nos
primeiros 20 a 30 s, e as fases só começam aos 150 s: a medição se perderia. As linhas passaram a começar com `crash:cool` (sobram uns 14 KB) e `fb   cool:`.
O `0280` já traz isso, e o `tools/pack_calor.py` faz a mesma troca, de igual tamanho, no kernel da run 52456454017, sem mudar código.

Pacote `calor-1.zip`: SHA-256 `fc271dae34e84f03aa7f2ed0be70c03cb264f649a0a82026115e0cfffbbdb7cf`, com o kernel `e4788e35b3db15c5088c7a97cccb1aa397372d05ca0940dd6d5b511a00b4c938`.

Kernel do kit 2 compilado em 29/12/2026 na run 52534031215 (4e4cdbb): SHA-256 `05373b9739677da941e508aff257814af83fc69767ecaa10725cc1cc5cf4ff0f`.

Pacote `calor-2.zip`: SHA-256 `fa93b51f2e8ab55bbc265b8921acd4a72cd630b90c5cc2185cdceedc5307d215`.

Kernel do kit 3 compilado em 29/12/2026 na run 52551319410 (947b94f): SHA-256 `b5357b5dc4c7900282fc861eaf491e7391a9da2e2b7b5bfd89e0cbbadc62f237`.

Pacote `calor-3.zip`: SHA-256 `2a1f95b04e29e6ecfa767a476ae3ff8a1abcc2e4214f718edf6c4034571d8b56`.

Kernel do kit 5 compilado em 29/12/2026 na run 52631673507 (7404a3a): SHA-256 `dc40acd1c111b0e009abf1352fc2bbf6695d1f1d267b46b9bdd28e5248dab674`. O da run 52627587643 não tem a correção do
repouso profundo e não foi usado.

Pacote `calor-5.zip`: SHA-256 `412af6fd13db10b820a634ef442db9f62323a0ec11fe47a63963fc330cd9b325`.

Kernel do kit 6 compilado em 30/12/2026 na run 52656997883 (52edfc4): SHA-256 `9990fd448393f71945bdd57a09a71766d56c6da6c2b79a59d7518df0399bdeab`. Leva o `0290` (Safari). A run 52654448898 parou num
protótipo que faltava, e as duas de antes não acharam máquina.

Pacote `calor-6.zip`: SHA-256 `fb434951a118d8088c553c465417821add36d4143340e5055b6e2e8bc58f8569`. Imagens: "Calor 6" `af63149b8ed00a3c…`, "Calor 6, repouso profundo" `293b75a765dd1f04…`.
