# Alto-falante do S21 Ultra: driver em etapas (`s21snd`)

**Nada disto rodou no S21 Ultra ainda.** O caminho foi ouvido em um Galaxy S21+ com Linux
([t2s-mainline-linux](https://github.com/jimmycarles9991-glitch/t2s-mainline-linux), 14/12/2026). Este kit só faz o aparelho tocar
quatro bipes curtos vindos do kernel. O som do iOS é a etapa seguinte.

## O caminho

    memória > RDMA8 (DMA) > SIFS1 (mixer) > UAIF2 (porta serial, 48 kHz) > CS35L41 0x40 (embaixo) e 0x41 (em cima)

O processador de áudio da Samsung (Calliope) nunca é ligado. Mesmo assim o arquivo assinado dele, `calliope_sram.bin`, é
necessário: sem ele o hipervisor entrega zeros ao DMA de áudio. O driver copia o arquivo para a SRAM de áudio, pede ao
hipervisor para conferir a assinatura (HVC `0xC6000110`) e para abrir a memória (HVC `0xC6000102`).

O arquivo sai do `/vendor/firmware` do próprio aparelho, no Termux, e vai dentro da BOOT que você monta. Não está no git nem no
kit. Não compartilhe a BOOT montada.

## Etapas

O parâmetro de boot `s21snd=N` escolhe até onde ir. Cada etapa inclui as anteriores. Sem o parâmetro, nada é tocado.

| N | O que faz | Risco |
|---|---|---|
| 1 | Lê a alimentação dos amplificadores (LDO2) e o domínio de áudio; tira os amplificadores do reset e lê a identificação | Baixo |
| 2 | Liga o bloco ABOX, copia o firmware e faz as duas chamadas ao hipervisor | Pode travar |
| 3 | Relógios, rotas e DMA de silêncio por meio segundo; mede a velocidade. Amplificadores em reset | Pode travar |
| 4 | Quatro bipes de 1 kHz, 0,4 s cada, um mais alto que o outro, em um alto-falante | Pode travar |

Outros parâmetros: `s21sndamp=1` (embaixo, padrão) ou `2` (em cima, que também é o do ouvido); `s21sndwait=40` (segundos até começar).

## Travas de segurança

- **LDO2 nunca é escrito.** Mudar o modo dele reiniciou este mesmo modelo no Linux da omnipha. O driver só lê, e desiste se o
  valor não for `EC` (ligado, 1,8 V).
- Antes de cada acesso que pode travar, o log recebe uma linha `S21SND > ...`. Se o aparelho parar, a última diz onde foi.
- Toda espera tem limite. Em qualquer falha, o DMA para e os dois amplificadores voltam ao reset.
- O amplificador é ligado mudo, com o menor ganho e o menor pico de corrente do boost (1600 mA; o de fábrica é 4100 mA). O bipe mais alto
  fica cerca de 22 dB abaixo do que o port do S21+ toca. Ainda não há proteção de alto-falante, então nada mais alto por enquanto.
- O HVC `0xC6000108` (restaurar a S2MPU) não é usado: sem um backup antes, ele zera a proteção de memória do áudio.

## Memória reservada

O anel do DMA usa `0x95800000` a `0x9580FFFF`, na parte baixa da RAM que o XNU não usa: depois da janela do Wi-Fi (termina em
`0x93400000`) e antes da câmera segura (`0x96000000`). Outros drivers não devem usar essa faixa.

## Como ler o log

| Linha | Quer dizer |
|---|---|
| `1: LDO2 ec` | Alimentação certa |
| `1: SCL gpp9-2: 40 ok id 35a40 ...` | Amplificador respondeu. `SILENT` = não respondeu |
| `1: amp 40 OTP map 2 header ...` | Só no driver de 28/12 em diante: o tipo dos ajustes de fábrica do amplificador. `(UNKNOWN)` = a etapa 4 vai parar antes de ligar |
| `2: signature check -> 0` e `2: memory opened -> 0` | Hipervisor aceitou |
| `3: DMA ... = 48000 Hz` | DMA andando na velocidade certa |
| `4: tones done` | Os quatro bipes foram enviados |
| `END: step 4 of 4 good` | Tudo certo até a etapa pedida |

Se a etapa 3 der 48000 Hz e a 4 terminar sem som, a suspeita é o DMA ainda lendo zeros.

## Revisão de 28/12/2026 (ramo `claude/alto-falante-3`)

Conferido, só no computador, contra as fontes:

- Os dois amplificadores já responderam neste mesmo modelo (SM-G998B) no Linux da omnipha: `35a40`, revisão `A0`, em `0x40` e `0x41`, nos mesmos
  pinos e com o LDO2 em `EC`. É o que a etapa 1 deve mostrar.
- Os 99 ajustes de fábrica do amplificador batem com a tabela do Linux; rotas, DMA e ordem de partida batem com o caminho que foi ouvido no S21+.
- O `alto-falante-2.zip` está íntegro: a imagem da etapa 1 é a BOOT do kit 126 com o kernel novo e `s21snd=1`, e nada mais.

Corrigido no driver, para o próximo kit (o `alto-falante-2.zip` não tem isto, e a etapa 1 dele não depende disto):

- O driver só aceitava 3 dos 5 tipos de ajuste de fábrica que o Linux aceita e exigia um cabeçalho que o Linux não exige. Num amplificador
  dos outros tipos, a etapa 4 pararia sem tocar. Agora aceita os 5 e lê cada palavra duas vezes, para um erro do barramento não virar ajuste.
- A etapa 1 passa a mostrar esse tipo e o estado do amplificador, só com leitura.

Continua sem resposta até o teste: se o hipervisor deixa o DMA ler a nossa faixa de memória, com a SysMMU desligada. No S21+ ela estava ligada.

## Resultado no aparelho: etapa 1 (log 140, 28/12/2026, 01:25, `alto-falante-2.zip`)

Passou inteira, sem travar, com máxima de 84 °C no processador:

    1: LDO2 ec (EC = on, 1.8 V)
    1: audio domain cfg 00000001 status 00000001 pad 00200860
    1: gpb1 con 00000000 dat 04, gpb2 con 00000000
    1: gpp9 con 00000000 dat 0c pud 00001111
    1: SCL gpp9-2: 40 ok id 35a40 rev a0, 41 ok id 35a40 rev a0
    END: step 1 of 1 good

- Os dois amplificadores respondem pelo nosso I2C feito à mão, com o relógio em `gpp9-2`, como suposto.
- O domínio de áudio já vem ligado do carregador, então a etapa 2 pode começar.
- Falta saber o tipo dos ajustes de fábrica (só o driver novo mostra), a PLL de áudio e a resposta do hipervisor.

## Resultado no aparelho: etapa 4 (log 147, 28/12/2026, 16:22, `alto-falante-3.zip`)

Sem som e sem travar, com máxima de 90 °C. Parou na etapa 3, antes de o amplificador ser ligado:

    2: signature check -> 0, memory opened -> 0
    3: PLL ... = 1179648635 Hz
    3: SysMMU ctrl 00000024 vm 00000000
    3: DMA 0 frames in 510209 us = 0 Hz (48000 wanted), status 00000000 uaif 01880015
    END: step 2 of 4 good

- **Provado:** o hipervisor aceitou o firmware e abriu a memória, a PLL está na velocidade certa e os amplificadores têm ajustes de fábrica do
  tipo 3 (o kit 2 também os aceitaria). O DMA não andou.
- **Erro nosso, provado no código:** o driver ligava o RDMA8 à saída SIFS2 (`0x210` = 8), e não à SIFS1 (`4`). A revisão de 28/12 disse que as
  rotas batiam com o caminho ouvido, e estava errada neste ponto; o teste de computador repetia o mesmo engano.
- **Inferência:** foi isso que deixou o DMA parado. Só o próximo teste confirma.

O kit 4 corrige a rota. O teste no computador agora compara os 30 registradores com os que o driver do t2s deixa, obtidos rodando o código dele.
Se o DMA não andar, o kit tenta mais uma vez com as unidades de sincronismo ligadas e anota o estado do caminho no log.

`alto-falante-4.zip` (SHA256 `6a8152cb...cbdd`, kernel da run 52379083400) foi montado e conferido no computador em 28/12/2026. Ainda não rodou no
aparelho. O que o log deve dizer:

- `3: DMA` perto de 48000 Hz e bipes ouvidos: caminho completo.
- `3: DMA` perto de 48000 Hz e nenhum bipe: o DMA anda, mas pode estar lendo zeros (tradução de endereços) ou o amplificador não abriu.
- `3: DMA` em 0 nas duas tentativas: a rota não era a única causa; as linhas do estado do caminho dizem onde parou.

## Resultado no aparelho: bipes (log 149, 28/12/2026, 20:53, `alto-falante-4.zip`)

**O Romário ouviu os quatro bipes.** Não travou, com máxima de 87 °C e o iOS em uso.

    3: DMA 24016 frames in 500228 us = 48010 Hz (48000 wanted), status 8020000c uaif 01880015
    4: tones done, amplifier status 00400000, DMA at 3320
    END: step 4 of 4 good

- **Provado:** o DMA andou na primeira tentativa e leu a nossa memória com a tradução de endereços desligada. Era a rota errada que o parava no kit 3.
- O amplificador não acusou defeito. O primeiro bipe, 40 dB abaixo do máximo, já se ouve: o aparelho toca mais alto do que se esperava.

## Resultado no aparelho: o som do iOS (log 153, 29/12/2026, 01:13, `alto-falante-ios-1.zip`)

**O vídeo do YouTube saiu limpo pelo alto-falante de baixo, e o volume mudou com os botões** (Romário). Não travou, com máxima de 90 °C.

- O amplificador levou 65 ms para ligar, quase todos os 70 ms de espera. No computador simulado eram 7.
- O volume do dispositivo ficou em 1,0 o tempo todo: quem atenua é o próprio iOS, antes de entregar o som.
- Antes do vídeo, nenhum outro som chegou ao driver. Durante o vídeo o log não os separa.
- A sessão só terminou no reinício, e por isso o log não tem a contagem de atrasos.
- No máximo ficou baixo (Romário).

## O som do iOS (etapa 5, ramos `claude/alto-falante-som` e `claude/alto-falante-som-2`)

O caminho: app > `mediaserverd` > `SweetAudio.driver` > `/dev/s21-sound` > driver do kernel > alto-falante de baixo. Com `s21snd=5` o kernel faz as etapas
1 a 3, prepara o amplificador, mudo e desligado, e cria `/dev/s21-sound`, uns 40 s depois de ligar.

- **`SweetAudio.driver`** (a saída muda, `docs/audio-mudo.md`) procura esse dispositivo a cada 2 s. Quando ele aparece, cada pedaço de som vai para lá com
  a hora em que deve tocar e o volume do iOS. Sem o dispositivo, ele conta o som e o descarta, como antes. `s21audio=1` põe a versão nova na raiz.
- **No kernel**, uma tarefa acorda a cada 10 ms e enche a memória do DMA 50 ms à frente. O som sai 70 ms depois da hora, e o iOS é avisado disso para
  a imagem esperar.
- **Os relógios** do DMA e do processador vêm do mesmo cristal. Se mesmo assim se afastarem 5 ms, o driver acerta a posição e conta um `slip`.

O pacote `alto-falante-ios-1.zip` (kernel da run 52422357458) foi montado e conferido no computador em 28/12/2026.

### Proteção do alto-falante

- Filtro que corta os graves abaixo de 300 Hz (24 dB por oitava).
- Teto de -12 dB, o nível do último bipe (`s21sndtop=6..40` muda), com limitador.
- Ganho e corrente mais baixos do amplificador, como nos bipes.
- As falhas que o amplificador avisa (curto, calor, reforço) são lidas 5 vezes por segundo; na terceira, o som acaba até o próximo boot.
- Só fica ligado enquanto há som, mais 3 s. Antes de reiniciar ou desligar, os dois amplificadores voltam ao reset (`0268`).

### Teste 2: dois alto-falantes e mais volume (ramo `claude/alto-falante-som-2`; ainda não rodou no aparelho)

- `s21sndamp=3`: o canal esquerdo vai para o alto-falante de cima e o direito para o de baixo. Se o de cima não responder, o de baixo toca os dois canais.
- Os dois amplificadores ligam ao mesmo tempo. Se ligarem depois da hora do primeiro som, o som todo espera a diferença, em vez de sair cortado, e volta à
  hora certa na primeira pausa de meio segundo.
- Eles ficam ligados 10 s depois do último som, e não 3. A cada 15 s o log diz atrasos, acertos e picos.
- **Quanto o volume pode subir.** O projeto do S21+ (`t2s-mainline-linux`, `docs/AUDIO_STATUS.md`) toca nos dois alto-falantes, com estes amplificadores, nos
  níveis da One UI: -3,4 dB digitais e ganho analógico no passo 14. O teste 1 usou -12 dB e o passo 0, ou seja, 22,6 dB abaixo. O teste 2 usa -6 dB e o passo
  4: sobe 10 dB e ainda fica 12,6 dB abaixo. O máximo que os argumentos aceitam (`s21sndtop=4 s21sndgain=8`) fica 6,6 dB abaixo.
- É outro aparelho da mesma linha, e a One UI mede temperatura e movimento do alto-falante, o que aqui não existe. Por isso a folga.

### O que o log deve dizer

| Linha | Quer dizer |
|---|---|
| `snd: S21SND 5: /dev/s21-sound is there` | O kernel está pronto |
| `sweetaudio: S21SPK1 the speaker is the kernel's` | O serviço de som achou o alto-falante |
| `5: sound begins, amplifier on in N us` | O primeiro som chegou |
| `5: sound ends after N ms: ... late, ... slips, peak ...` | Quanto tocou, quanto chegou tarde e o nível |
| `5: amplifier fault`, `the DMA stopped` | Defeito; o som para |

## O que falta depois

1. O teste 2: dois alto-falantes, mais volume e sons curtos.
2. Volume perto do da One UI, que pede medir a corrente e a tensão do alto-falante, como ela faz.
3. Juntar com os outros kits. Os números `0260` e `0261` também são do kit de vídeo.

## Origem

Só fatos (endereços, ordem, valores) foram tirados dos projetos; o código é nosso. Registradores do ABOX e desbloqueio: t2s-mainline-linux
(GPL-2.0). Medidas no SM-G998B e alerta do LDO2: omnipha/linux-samsung-s21-exynos2100 (GPL-2.0). Preparo do CS35L41: jesvi-eulah/Jesvi-iOS.

Código: `xnu/patches/0260-s21-sound.sh` e `0261`. Testes no computador, com um aparelho simulado: `tools/test_sound.py`.
