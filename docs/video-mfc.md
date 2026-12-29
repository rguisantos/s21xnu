# Vídeo pelo decodificador do chip (MFC do Exynos 2100)

Estado em 28/12/2026, ramo `claude/video-mfc-2`:

| Etapa | O que faz | Estado |
| --- | --- | --- |
| 1 e 2 | olhar e ligar o bloco | **passou no aparelho** (log 138, `video-chip-1.zip`, teste 1) |
| 3 e 4 | firmware e dois vídeos curtos | **passou no aparelho** (log 146, `video-teste2b.zip`): H.264 e HEVC, 6 de 6 quadros iguais à referência |
| 5 | o iOS usa o decodificador | **passou no aparelho** em baixa resolução (log 152, `video-teste3.zip`): três vídeos H.264 no Safari, sem erro; falta 720p, 1080p e HEVC pelo iOS |

Sem `s21mfc=` na linha de boot o kernel não toca no bloco, e o `mediaserverd` não recebe biblioteca nenhuma.

## Log 138: o teste 1 passou

```
mfc: S21MFC 1 look: domain conf 00000001 status 00000001 | clock mux 00000000 div 00000003 gate 00200000
mfc: S21MFC 2 the domain was on; user mux 00000010 -> 00000010 busp div 00000001, codec Q-channel 003f0002 state 00000004
mfc: S21MFC 2 sysmmu0 version 80200001 ctrl 00000024, sysmmu1 version 80200001 ctrl 00000024
mfc: S21MFC 2 codec: risc 00000000 state deadc0de bus 00000000 pending 00000000/00000000 base 00000000 fw 4062e050 version dac22283
mfc: S21MFC end: every step asked for passed
```

- O domínio de energia já vem ligado do bootloader, e os registradores respondem.
- Os dois SysMMUs estão desligados (bit 0 do `ctrl` em zero). Falta provar que assim eles passam o endereço físico.
- Sem pânico nem travamento; a volta foi pelas teclas de volume. Pico de 86 °C no processador.

## Log 139: o teste 2 parou por falta do firmware

`s21mfc=4` rodou, mas o arquivo não estava na raiz do iOS, e o kernel parou antes da etapa 3, como previsto:

```
mfc: S21MFC 3 no /usr/bin/mfc_fw.bin (2)
mfc: S21MFC end: stopped; video stays in software
```

As etapas 1 e 2 passaram de novo. Nenhum vídeo foi decodificado, então o teste não diz nada sobre o decodificador. O log não guarda o começo do boot,
onde ficam as linhas `drop:`; por ele não dá para saber se o firmware não foi gravado no pacote ou se não foi copiado.

## Log 143: parou no mesmo ponto

O teste 2 repetido também terminou em `S21MFC 3 no /usr/bin/mfc_fw.bin (2)`. Sem travamento; bateria a 47 °C e pico de 92 °C no processador. O log ainda não
diz por que o arquivo falta: a gravação pelo `firmware.sh` é separada da instalação pelo app, e nada impede instalar sem ela.

Por isso o `video-teste2b.zip` (SHA-256 `fb7ec91f6faa46705b487afff9ae2c1b0b6a41e10dc235f8c3a098e36f9c7bbb`, `tools/pack_video_t2.py`) faz tudo em um comando, `bash teste2.sh`: grava o
firmware, relê o pacote, prepara a BOOT e só então pergunta se grava. Não tem `kit.json`, para o app não o instalar sem o firmware. Se depois dele o arquivo
ainda faltar, o defeito está na cópia feita pelo kernel (`0176`), e o próximo kernel precisa guardar as linhas `drop:`.

## Log 145: o teste rodou, mas o log perdeu o resultado

Com o `video-teste2b.zip` ele chegou à pergunta "sim", o que o script só faz depois de reler o firmware no pacote. O iOS ficou de pé até a volta pelas teclas,
aos 177 s; bateria a 42 °C e pico de 90 °C no processador. Não há nenhuma linha `S21MFC`: o teste escreve por volta dos 40 s, e o anel de 128 KiB só guardava
o que veio depois. Não dá para dizer se a raiz recebeu o firmware nem se o chip decodificou.

- Repetir com o mesmo kit, voltando 1 minuto depois da tela de bloqueio (nos logs 139 e 143 as linhas ainda estavam no anel).
- O `0266` dá 12 KiB próprios às linhas `mfc:` e `drop:`, repetidas no fim do log. Entra no kernel do teste 3.

## Log 146: o chip decodificou H.264 e HEVC

O mesmo `video-teste2b.zip`, com volta aos 111 s. Pela primeira vez o firmware chegou à raiz:

```
mfc: S21MFC 3 firmware 1048576 bytes at a0000000: signature check 0 (good)
mfc: S21MFC 3 PASS: the firmware runs, date 24-02-20 (45240220), codec version 1500010c
mfc: S21MFC 4 H.264: 176x144 shown 176x144, stride 176, planes 28160 + 15616, 3 pictures held at least, 10496 + 1 x 8064 bytes of its own
mfc: S21MFC 4 H.264 PASS: 6 of 6 frames right
mfc: S21MFC 4 HEVC: 176x144 shown 176x144, stride 176, planes 25600 + 15616, 4 pictures held at least, 30976 + 4 x 2816 bytes of its own
mfc: S21MFC 4 HEVC PASS: 6 of 6 frames right
mfc: S21MFC end: every step asked for passed
```

- O CRC de cada um dos 12 quadros é o da referência. Não houve erro, travamento nem reinício. Bateria a 45,2 °C, pico de 90 °C no processador.
- Fica provado neste aparelho: a assinatura pelo hipervisor, a memória em `0xA0000000`, o acesso com os SysMMUs desligados (endereço físico) e os registradores
  herdados do driver do Scion. O `s21mfcwin=1` não foi preciso.
- Não fica provado: resoluções maiores que 176x144, fluxos longos, velocidade e o uso pelo iOS (etapa 5).
- Nos logs 139 e 143 a causa era a falta do firmware no pacote, não a cópia do kernel: o mesmo kernel o achou quando o script o gravou.

## Log 152: o iOS decodifica pelo chip

O `video-teste3.zip` (29/12/2026, 00:01 local; o log traz o SHA-256 da imagem). O `drop:` escreveu a biblioteca, o `mediaserverd` subiu com ela na primeira
tentativa e não caiu, e o Safari passou três vídeos pelo bloco:

```
user: mfc: S21MFC mediaserverd: decoders registered for avc1 (0) and hvc1 (0)
mfc: S21MFC 5 /dev/s21-mfc ready: H.264 HEVC
mfc: S21MFC 5 session 1 ends: 92 units in, 92 pictures out, 0 dropped, 0 errors; decode 2364 us (most 2784), copy 202 us
mfc: S21MFC 5 session 2 ends: 339 units in, 339 pictures out, 0 dropped, 0 errors; decode 2356 us (most 2738), copy 196 us
mfc: S21MFC 5 session 3, H.264 480x640: the firmware keeps 3 pictures, room for 213 of 471040 bytes
```

- As sessões 1 e 2 são de 360x640. A 3 ainda estava aberta quando ele voltou pelas teclas. São 431 quadros contados, em cerca de 2,4 ms cada.
- O `0266` funcionou: as linhas `mfc:`, `user: mfc:` e `drop:` estão no fim do log.
- Sem pânico nem travamento. Bateria a 40,2 °C, pico de 86 °C no processador. No log 142, com vídeo por software, o pico foi 91 °C, mas o tempo, a carga e a
  temperatura inicial eram outros: não serve de comparação.
- O log não prova a imagem na tela (cor, fluidez); isso depende do que ele viu.
- O `MediaRemoteUI` caiu duas vezes ao tocar. Já caía nos logs 139 e 142, com vídeo por software: não é do decodificador.

## YouTube parado no Safari: é a falta de saída de áudio, não o decodificador

Na rodada do log 139, com o vídeo em software, o Romário abriu Shorts no Safari e só viu a imagem parada.

- O log mostra superfícies de vídeo (brilho e cor separados) de 360x640 e, depois, até 786x1704, mas só 8 em 1800 quadros de tela. Um vídeo tocando daria
  dezenas por segundo. É o que se espera de primeiros quadros decodificados e um relógio que não anda. O log não traz erro do Safari nem do `mediaserverd`.
- A causa já estava escrita em `audio/SweetAudio.c`: sem um dispositivo de saída de áudio, um vídeo com trilha de som não sai da velocidade 0, e "YouTube
  cannot play". A raiz do p3s não tem o `SweetAudio.driver`, e o `VirtualAudio.plugin` está desligado (`NOTES.md`, Kit 124). É a causa provável, não testada.
- O chip não muda isso. Falta pôr na raiz o `SweetAudio.driver` e religar o `VirtualAudio.plugin` (`tools/s21-root-fixes.py`). O pacote do `s21drop` só grava em
  `/usr/bin`, então isso pede outra ferramenta ou uma raiz refeita.
- **Confirmado no aparelho (log 142, 28/12/2026):** com a saída de áudio muda (`docs/audio-mudo.md`, ramo `claude/audio-mudo`), o YouTube andou no Safari. Ela
  fica na raiz do iOS, então o teste 3 pode usar o YouTube.

## O que foi descoberto

- O chip tem dois núcleos MFC, versão `1500010c` e `1500010d`. Usamos só o primeiro.
- O driver do Scion para o Galaxy S9 (Exynos 9810, MFC v10) usa 56 registradores na sessão de decodificação. Comparados por
  nome com o cabeçalho da Samsung para o Exynos 2100, os 56 têm o mesmo endereço, e as opções de início batem. É um bom
  sinal, não uma prova: o firmware é outro.
- O Scion tem duas partes para o lado do iOS: a do 16.5 (`userland/src/mfc_decoder.c`, que registra decodificadores no
  VideoToolbox dentro do `mediaserverd`) e a do 27. A do 16.5 é a que interessa ao nosso 16.7.16. Segundo a documentação deles, a etapa
  final da linha 16.5 não tem registro de teste em aparelho; a do iOS 27 rodou H.264 e HEVC até 1080p no S9.
- Codecs que o iOS entregaria ao chip: H.264 e HEVC. VP9 e AV1 não passam por esse caminho no Safari. Vídeo protegido (DRM) fica
  de fora.

## O que muda do S9 para o S21 Ultra

| Assunto | S9 | S21 Ultra |
| --- | --- | --- |
| Registradores do MFC | `0x178D0000` | `0x186D0000`, interrupção SPI 428 |
| Energia | PMU `0x14064068` | PMU `0x15860000` + `0x2780`, estado em `+0x2784` |
| Relógio | CMU_MFC `0x17800000` | CMU_MFC0 `0x18600000`; origem em CMU_TOP `0x1A330000` (`0x10B8`, `0x18B0`, `0x20BC`) |
| SysMMU | `0x17880000`, `0x178A0000` | v8, `0x18670000`, `0x186A0000` |
| Firmware | carregado sem conferência | assinatura conferida pelo hipervisor: HVC `0xC6000110`, depois `0xC6000102`, subsistema 2 |
| Religar a energia | SMC `0x82000410` (`0x17810204`) | SMC `0x82000410` (`0x18610204`) e HVC `0xC6000108` |
| Memória | 128 MB reservados pelo carregador | `0xA0000000`, RAM que o Android usa e o XNU não |

Fontes: kernel GPL da Samsung em `GoRhanHee/android_kernel_samsung_exynos2100_o1s` (5fdc9b765eb3, é o do S21, mesmo chip) e
`Scion-Project/scion-kernel`. Do kernel da Samsung só foram usados fatos (endereços, valores, ordem). Do Scion entraram, sem
mudança e com o sim do Romário de 28/12/2026, a sessão de decodificação e os vídeos de teste (`0259`, licença MIT-0, em
`xnu/patches/THIRD_PARTY_SCION.md`).

## O que o kernel faz agora (`0259` a `0261`)

`s21mfc=N` vai até a etapa N, 25 segundos depois de a raiz montar. Uma etapa que falha encerra tudo até o próximo boot, e o
vídeo continua por software.

1. **Olhar:** lê o estado da energia e do relógio. Não escreve nada.
2. **Ligar o bloco:** energia, proteção de barramento, relógio; lê os registradores do MFC e dos SysMMUs.
3. **Firmware:** lê `/usr/bin/mfc_fw.bin`, pede ao hipervisor que confira a assinatura, liga o processador do bloco e espera a resposta.
   Sem o arquivo, a etapa 2 ainda roda e a 3 é dada como parada.
4. **Decodificar:** passa pelo chip dois vídeos curtos embutidos no kernel, um H.264 e um HEVC, de seis quadros de 176x144. Cada
   quadro tem o CRC-32 comparado com o que o ffmpeg produz. As tabelas de CRC foram refeitas aqui com o ffmpeg e batem.

No log, procure `mfc: S21MFC`. O resultado esperado da etapa 3 é `S21MFC 3 PASS: the firmware runs`, com a data do firmware. O da etapa 4 são
duas linhas: `S21MFC 4 H.264 PASS: 6 of 6 frames right` e a mesma para HEVC. O HEVC desse teste ainda não tinha rodado em aparelho nem no Scion
quando a tabela deles foi escrita, então uma falha só no HEVC não condena o H.264.

## Etapa 5: o iOS usa o decodificador

O kernel (`0260`) faz as etapas 1 a 4 e só então abre `/dev/s21-mfc`. Um codec que falhou na etapa 4 não é oferecido.

- `0262`: com `s21mfc=5`, o `mediaserverd` sobe com `DYLD_INSERT_LIBRARIES=/usr/bin/libs21mfc.dylib`. Isso vale para as quatro primeiras
  partidas de cada boot: se a biblioteca derrubar o processo, ele volta a subir sem ela.
- `userland/s21mfc/s21_mfc_decoder.c`, adaptado do `mfc27.c` do Scion (MIT-0), registra H.264 e HEVC no VideoToolbox. Procura as funções
  privadas pelo nome; se faltar alguma, não registra nada e o vídeo fica por software.
- O dispositivo só abre para root e para o `mediaserverd`, uma sessão por vez. A segunda recebe `EBUSY` e deve cair no software.
- Quadro com erro nunca é entregue. O kernel copia o quadro para o buffer do iOS; ainda não há superfície sem cópia.
- A memória cresceu para 128 MB em `0xA0000000`: 1 MB de firmware, a sessão até 32 MB e os quadros até 128 MB. Os quadros são lidos com cache,
  limpo antes de cada leitura.
- A assinatura do firmware agora é conferida depois de o bloco ligar, como a Samsung pede.
- `s21mfcwin=1` pede ao hipervisor que abra a memória da sessão ao bloco. É para o caso de o firmware rodar e o teste de decodificação ficar sem
  resposta; sem ele, o pedido não é feito. O log 146 mostrou que não é preciso neste aparelho.

No log: `S21MFC 5 /dev/s21-mfc ready: H.264 HEVC`, `S21MFC mediaserverd: decoders registered for avc1 (0) and hvc1 (0)` e, a cada vídeo,
`S21MFC 5 session N ...`, com quadros entregues, erros e tempo por quadro.

### O kit

1. `.github/workflows/xnu.yml` compila o kernel e `s21mfc.yml` compila e testa a biblioteca no macOS.
2. `.github/workflows/mfc2-files.yml` junta os dois em um arquivo pequeno, `mfc2-files`.
3. `python3 tools/pack_video2.py kit127.zip mfc2-files.zip S21-baremetal video-teste3.zip` põe o kernel na BOOT do kit 127 e confere tudo de novo.
   `tools/test_pack_video2.py` testa o empacotador e o `teste3.sh` com um celular de mentira. O `teste3.sh` é o `teste2.sh` que já rodou no aparelho, com a
   biblioteca. Não há `kit.json`, para o app não instalar a BOOT sem o firmware e a biblioteca.

Biblioteca: run 52228021619 (SHA-256 `d154ba87d483665ea8046b20f715fbcff0691db25835d3467672c9ca6068aa91`, passou no teste no macOS). Kernel:
run 52410858827 (SHA-256 `a088e605176b2d60fb49aad53288dea1f931a612df3b53f47cecefb4ee82c298`), com o `0266` e a correção abaixo. Os dois juntos: `mfc2-files` da run 52410940146.
Kit do teste 3: `video-teste3.zip` (SHA-256 `9666cf7faf6a3b5f92daf74d7ec24e5e968d14e28318c702a995e74a846c54eb`), montado em 28/12/2026; rodou no log 152.

**Não usar** os kernels das runs 52225438283 (`64f5323d…`) e 52380052416 (`be42d0a6…`), nem os `mfc2-files` das runs 52230786838 e 52389429490. A etapa 5 deles
zerava sete contadores com um `memset()` só, a partir do primeiro. No XNU o `memset()` confere o tamanho do membro apontado (4 bytes, contra 40 pedidos) e
chama `panic()`: o aparelho reiniciaria ao abrir o primeiro vídeo. O clang avisava no log da compilação, e isso só foi visto em 28/12/2026, antes de rodar no
aparelho. As etapas 1 a 4, do log 146, não passam por ali.

- Correção no `0260`: os contadores são zerados um a um.
- `tools/test_mfc.py` agora usa o `memset()` e o `memcpy()` conferidos, como o kernel; com o código antigo ele falha.
- O `xnu.yml` para se o clang avisar de novo, e o `pack_video2.py` recusa os dois kernels.

## Riscos do teste

- Ler um registrador de um bloco sem relógio trava o aparelho e causa reinício. Por isso a etapa 2 confirma a energia antes.
- Que `0xA0000000` está livre vem do mapa de memória do Android e do Wi-Fi, que usa `0x92400000` do mesmo modo. Funcionou no log 146, com vídeos pequenos.
- O hipervisor pode deixar o firmware rodar e mesmo assim barrar o acesso do bloco à memória da sessão. Nesse caso a etapa 4 para sem
  resposta, desliga o processador do bloco e registra.
- Se o domínio estava desligado, o hipervisor pode recusar devolver a proteção que nunca foi guardada. O driver para e registra.

- Etapa 5: um erro na biblioteca pode deixar o iOS sem som e sem vídeo naquele boot, porque o `mediaserverd` cuida dos dois.
- Etapa 5: se o bloco parar no meio de um vídeo, a sessão termina com erro. O iOS pode não trocar para software no meio do mesmo vídeo.

## O que falta

1. Levar a etapa 5 para o kit de uso diário, junto com o Bluetooth e o alto-falante, depois de provar resoluções maiores.
2. Medir vídeos maiores (720p e 1080p), a velocidade e o calor, e comparar com o decodificador por software.
3. Entregar os quadros direto em superfícies do iOS, sem cópia, e ligar a interrupção no lugar da espera.

### Para a etapa do VideoToolbox (informação de outro estudo, não conferida aqui)

- No iOS 16.7.16 (20H392), o projeto ios-redfin carrega o decodificador sem injeção, como
  `/System/Library/VideoDecoders/ExampleIPB.videodecoder`, que exporta `ExampleIPBDecoderRegister`. O `mfc_decoder.c` do Scion poderia entrar assim.
- O Safari manda um quadro e espera a resposta: o decodificador precisa trabalhar em ordem de decodificação (o `0260` já pede isso).
- Uma segunda sessão deve ser recusada na criação, para o iOS cair no decodificador por software.
- Fonte: `docs/namios-comparacao-p3s.md`, PR 138 do S21-baremetal. O Romário disse sim em 28/12/2026 aos testes
  `vtdecode` e `avplay` do NamiOS (MIT, com créditos).

## Teste no computador

`python3 tools/test_mfc.py` compila o código do kernel contra um chip simulado: a ordem dos passos, cada falha e as sessões do dispositivo.
O chip simulado não decodifica: ele confere o que recebe e devolve quadros feitos para ter o CRC certo, ou errado de propósito. O teste também confere que
os arquivos do Scion são os originais, pelo SHA-256.
