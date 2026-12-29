# Menos calor no iOS do S21 Ultra (`s21cool`)

Estado em 29/12/2026: o kit 1 rodou (log 154) e **quase não esfriou**; o kit 2 ainda não rodou. Ramo `claude/calor-1`, sobre `claude/audio-mudo` (217db2f), patch `0280`.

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
- Fases do `s21coolab=1` agora: `idle 1`, `idle 2`, `npu off`, `camera off`, `codec off`, `dark`, `bright` e `memory`. Cerca de 4 minutos, a partir dos 150 s.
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
5. **Memória mais lenta**, só com `s21mif=1352000`.

Nenhuma tensão é escrita e nenhuma velocidade sobe. Os passos de temperatura, os limites de 90 e 95 °C e o reinício em 105 °C não mudaram.

| Argumento | O que faz |
|---|---|
| `s21cool=1` | Tudo de 1 a 3 (padrão). `0` desliga; bit 0 = núcleos pequenos, bit 1 = descanso do X1 |
| `s21coolmon=0` | Sem as linhas de medição |
| `s21coolab=1` | As fases abaixo |
| `s21mif=<kHz>` | Memória nessa velocidade, 1352000 a 3172000. Desligado por padrão |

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

`python3 tools/pack_calor.py kit128.zip kernel-RUN.zip calor-2.zip` monta o pacote do app: "Calor 2", "Calor 2, sem mexer na memória" e "Kit 128
(voltar)". Os passos estão no LEIA-ME do pacote. Nada fica gravado no iOS.

Riscos: travar ou reiniciar quando um bloco é desligado, ou na troca de velocidade da memória.

Este kit não tem o som no alto-falante nem o vídeo pelo chip. Juntam-se depois, se ele passar.

## Depois, conforme a medição

Tela a 60 Hz, repouso profundo dos núcleos, GPU desligada quando parada, blocos sem uso desligados, economia de energia do Wi-Fi.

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
