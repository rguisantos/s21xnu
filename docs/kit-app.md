# S21 Kits: o app que instala o kit e traz o log

O app faz no Android o que antes era feito no Termux, e não grava nada por conta própria: quem troca a BOOT continua sendo o
`s21-troca.sh` que já está em `/cache/s21xnu`. Código em `tools/kitapp`.

## Primeira vez

1. Instale o `s21-kits.apk` e aceite o aviso de app desconhecido.
2. No KernelSU, em Superusuário, libere o **S21 Kits**. O KernelSU não pergunta sozinho.
3. Para enviar logs e baixar kits direto, crie no GitHub uma chave *fine-grained* só para o repositório privado `s21-kits`, com
   a permissão **Contents: Read and write**. No app, toque em **Configurar o GitHub** e cole a chave. Ela fica só no app.

## Cada teste

1. **Baixar kit do GitHub** ou **Escolher kit (.zip)**.
2. **Instalar e reiniciar no iOS**. O app confere o hash, o tamanho e o kit que está no aparelho antes de gravar. Com a bateria abaixo
   de 30% ou a 42 °C ou mais, ele avisa, e **Pular aviso e gravar** instala assim mesmo. As conferências do kit não têm como pular.
3. Para voltar: no iOS, segure Volume + e Volume − por 3 segundos até entrar na Fox, e desbloqueie a Fox.
   - Com a opção automática ligada, a Fox guarda o log, regrava a BOOT do Android e reinicia. **Isto ainda não foi testado no
     aparelho**; vem do suporte a `openrecoveryscript` do TWRP, base da Fox.
   - Se em 1 minuto nada acontecer, no Terminal da Fox: `mount /cache` e `sh /cache/s21xnu/s21-log.sh volta`.
4. Abra o app. Com o GitHub configurado, ele envia o log novo sozinho. Sem GitHub, use **Compartilhar**.

O app não tem como fazer a volta: enquanto a BOOT tem o iOS, o Android não liga.

## Formato do kit

Um zip com `kit.json` e as imagens, no topo ou dentro de uma pasta:

    {"kits": [{"nome": "Kit 125", "imagem": "kit125-boot.img.gz", "sha256": "<da imagem aberta>",
               "bases": ["<hash aceito em /cache/s21xnu/xnu-boot.img>"], "aviso": "texto mostrado antes de gravar"}]}

A imagem tem 64 MiB e pode vir em `.gz`. Sem `bases`, o kit aceita qualquer BOOT preparada. O app só troca a BOOT: pacotes de
bibliotecas (o drop de Mesa e Metal) ainda são pelo Termux.

## Segurança

- O log só é enviado se o GitHub disser que o repositório é privado.
- Quem puder escrever em `kits/` escolhe o que o app oferece para gravar, com a sua confirmação. Não dê acesso a outras pessoas.
- A chave que assina o APK não está no git, porque quem a tiver pode atualizar um app com root. Ela fica nos arquivos do projeto,
  em `kits/app-key`. Sem ela, uma versão nova só entra depois de desinstalar a antiga.

## Compilar e testar

`tools/kitapp/build.sh CHAVE.p12 SAIDA.apk` usa só pacotes do Ubuntu. Some 1 em `tools/kitapp/VERSION` a cada versão entregue.
`kit-app.yml` roda `test_kitapp.py` (os scripts reais com arquivos no lugar das partições, e o GitHub simulado) e
`emulator_test.py` (o app em um Android 14 emulado, com um `su` de mentira).
