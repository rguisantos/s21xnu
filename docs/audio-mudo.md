# Saída de áudio muda no S21 Ultra (`s21audio`)

Estado em 28/12/2026: **funcionou no S21 Ultra** (log 142, `audio-mudo-1.zip`). O Romário viu o vídeo do YouTube andar no Safari.

## Log 142

- `S21AUD1 installed`, depois `initialized: Speaker, Hawking, Actuator, Codec`, uma vez só: o serviço de som e vídeo não caiu.
- `Speaker output starts` e `the speaker is given sound: 4096 frames, peak 8322`: o som do vídeo chegou e foi descartado.
- `MediaRemoteUI` caiu duas vezes, no mesmo ponto do log 139, de antes desta mudança.
- A bateria já estava a 45,8 °C, e o processador chegou a 91 °C. O vídeo ainda é decodificado por software.
- As linhas `asked of object` gastaram as 48 linhas guardadas do driver. O que veio depois do primeiro som não ficou no log.

## Por quê

No Safari, o YouTube mostra só o primeiro quadro (visto pelo Romário na rodada do log 139). O vídeo é decodificado, mas quem marca o tempo de um vídeo
com som é a saída de áudio, e o iOS deste aparelho não tem nenhuma. O `audio/SweetAudio.c`, vindo do z3sios (MIT), é uma saída que recebe o som e o
descarta.

O projeto original já passou por isso no S21+, em novembro: sem a saída, a velocidade do vídeo caía para 0 (run 234, commit `ecb87f4`). Depois dela
(`a3ca74b`), o Safari tocou MP4 e HLS, com o tempo andando e 789 quadros (run 239, commit `8b53185`). É um aparelho parecido, não uma prova para o nosso.

A raiz do p3s foi feita sem o `SweetAudio.driver`, e por isso o `tools/s21-root-fixes.py` afastou o `VirtualAudio.plugin` da Apple, que derruba o
`mediaserverd` quando não há dispositivo.

## O que o kernel faz (`0263` a `0265`)

Antes do `launchd`, conforme `s21audio`:

| Valor | O que faz |
|---|---|
| `1` | Grava `/System/Library/Audio/Plug-Ins/HAL/SweetAudio.driver`, relê, e só então devolve o `VirtualAudio.plugin` a `/Library/Audio/Plug-Ins/HAL` |
| `0` | Afasta os dois para as pastas `HAL.disabled`, o `VirtualAudio.plugin` primeiro |
| ausente | Não toca em nada |

- O driver vai dentro do kernel: o CI compila `audio/SweetAudio.c` e o `tools/audio_blob.py` o transforma no `0263`, que não fica no git. Não é preciso
  Termux nem raiz nova.
- O `VirtualAudio.plugin` nunca fica no lugar sem o dispositivo, nem quando uma gravação falha. Nada é apagado, e repetir não muda nada.
- A mudança fica na raiz e vale com os outros kits. Voltar a um kit antigo não a desfaz: para isso, `s21audio=0`.

## Testar

1. `python3 tools/pack_audio.py kit128.zip kernel-RUN.zip audio-mudo-1.zip` monta o pacote do app: "Saída de áudio muda (YouTube)", "Desfazer a saída de
   áudio" e "Kit 128 (voltar)".
2. No iOS, esperar 2 minutos, abrir um vídeo no YouTube pelo Safari por 1 minuto, voltar pela Fox e enviar o log.

No log, as linhas `sweetaudio:` ficam guardadas até o fim:

| Linha | Quer dizer |
|---|---|
| `S21AUD1 installed` | Os arquivos estão no lugar |
| `initialized: Speaker, Hawking, Actuator, Codec` | O `mediaserverd` carregou a saída |
| `Speaker output starts` | Um app começou a tocar |
| `the speaker is given sound` | O som chegou e foi descartado |

Se `installed` aparecer sem `initialized`, o `mediaserverd` não carregou o driver. Se `crash: mediaserverd` se repetir, usar "Desfazer".

Kernel compilado em 28/12/2026 na run 52343365170: SHA-256 `9aabe185a98ad2199047c1ca57a665924a580479b8d0d9a167b62dffcc5c1df5`, com o SweetAudio
`a6f7c2b4646276c2299bea51b800afa34b41a5f4bd63256836be2221db643f49`.

Pacote `audio-mudo-1.zip`: SHA-256 `b5dc62762d08afc523feba163636ae022b450c2af78beecc37d66afd6b72ad30`.

## Riscos

- O `mediaserverd` pode cair em laço e deixar o iOS lento. O Android, a recovery e o modem não são tocados.
- O `BTAudioHALPlugin.driver` continua afastado: som por Bluetooth é outra etapa.
- O vídeo anda sem som. No ramo `claude/alto-falante-som`, o `SweetAudio` passa a entregar o som ao alto-falante (`docs/alto-falante.md`).

## Testes no computador

`tools/test_silent_audio.py` roda o código do kernel sobre uma raiz de mentira: instalar, repetir, desfazer, falhas de gravação e de troca de lugar.
`audio/host_test.c` chama o driver num Mac, como o servidor de áudio faria. `tools/test_pack_audio.py` testa o empacotador.
