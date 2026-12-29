#!/usr/bin/env python3
"""Run with python3 tools/test_store_report.py."""
import unittest

from s21_store_report import ROLES, report


def frame(tick=2, phase='final', ui='0 0 0 0 0', shared='0 0 0 0 0', visible=1):
    for role in ROLES:
        tx, up, reject, close, err = {'ui':ui, 'shared':shared}.get(role, '0 0 0 0 0').split()
        yield (f'[PRIVATE] S21STORE1 {phase} n={tick} {role} live={visible} seen={visible} '
               f'try={tx} up={up} reject={reject} closeerr={close} errno={err}\n')


class StoreReport(unittest.TestCase):
    def test_no_marker_or_truncated(self):
        for rows in (['dvfs cputop: AppStore 70'], ['S21STORE1 sample n=2 ui live=0']):
            self.assertIn('Sem amostra', report(rows))

    def test_final_over_sample_and_replay(self):
        rows = list(frame(phase='sample')) + list(frame(ui='2 1 1 0 61')) * 2
        text = report(rows)
        self.assertIn('recuperação', text)
        self.assertIn('tentativas TCP 2 · conexões 1', text)
        self.assertIn('Houve conexão', text)
        self.assertNotIn('PRIVATE', text)

    def test_partial_later_frame_not_mixed(self):
        rows = list(frame(phase='sample')) + list(frame(3,ui='42 42 0 0 0'))[:1]
        self.assertIn('incompleto', report(rows))
        self.assertNotIn('42', report(rows))
        self.assertIn('Amostra insuficiente', report(rows[-1:]))

    def test_shared_not_store(self):
        self.assertIn('sem nova conexão', report(frame(shared='5 5 0 0 0')))

    def test_error_and_pending(self):
        text = report(frame(ui='1 0 0 1 60'))
        self.assertIn('tempo esgotado', text)
        self.assertIn('Erro TCP', text)
        self.assertIn('Houve tentativa', report(frame(ui='3 0 0 0 0')))

    def test_legacy_replay_and_other_apps(self):
        rows = ['dvfs cputop: 20s total 100% | PRIVATE 71 AppStore 17',
                'fb scaler xfer 3 AppStore: 1 -> 2 done (PRIVATE)',
                'fb scaler xfer 4 AppStore: 4 -> 2 FAILED (PRIVATE)',
                'fb scaler xfer 5 SpringBoard: 5 -> 6 done (PRIVATE)']
        text = report(rows + rows)
        self.assertIn('monitor de CPU', text)
        self.assertIn('concluídas 1 · falhas 1', text)
        self.assertIn('Sem amostra', text)
        self.assertNotIn('PRIVATE', text)
        self.assertNotIn('concluídas', report(rows + ['S21STORE1 enabled interval=5']))

    def test_product_activity_and_signal_replay(self):
        rows = [
            'bt: apps S21APPS117 Dee StoreKitUIService ProductPageExtension',
            'user: haptic: S21HAP121 StoreKitUIService _feedbackSupportLevel 0 -> 2',
            'user: haptic: S21HAP121 ProductPageExtension _feedbackSupportLevel 0 -> 2',
            'crash: ProductPageExten[123] #1 sig 9 exc 0 code 0x0 ns 2 rc 0x9 PRIVATE',
            'dvfs cputop: 20s total 168% | appstorecomponen 6 amsengagementd 20',
            'wifi: 31.0 W6 PASS: joined (PRIVATE)',
            'fb scaler xfer 23 MobileSafari: 458 -> 459 FAILED (format BGRA(0 planes, bpe 4) -> 422f(2 planes, bpe 4) not handled) 6 us',
        ]
        result = report(rows + rows)
        for expected in ('ProductPageExtension, StoreKitUIService', 'distintas 1 · SIGKILL com namespace de sinal 1',
                         'não suportadas 1', 'Wi-Fi associou', 'appstorecomponen', 'amsengagementd'):
            self.assertIn(expected, result)
        self.assertNotIn('PRIVATE', result)
        self.assertNotIn('Atividade em:', report(rows[:1]))
        self.assertNotIn('processo AppStore.', result)
        self.assertNotIn('SIGKILL', report(rows + ['S21STORE1 enabled interval=20']))

    def test_product_exit_not_treat_all_signals_as_kill(self):
        result = report(['crash: ProductPageExten[123] #1 sig 11 exc 1 code 0x1 ns 1 rc 0x9'])
        self.assertIn('distintas 1 · SIGKILL com namespace de sinal 0', result)

    def test_background_connection_before_opening(self):
        prior = [line.replace('service live=0 seen=0 try=0 up=0', 'service live=1 seen=1 try=2 up=2')
                 for line in frame(1, phase='sample', visible=0)]
        current = [line.replace('service live=1 seen=1 try=0 up=0', 'service live=1 seen=1 try=2 up=2')
                   for line in frame(3)]
        text = report(prior + current)
        self.assertIn('leituras 1 e 3', text)
        self.assertIn('sem nova conexão', text)
        self.assertNotIn('Houve conexão', text)
        self.assertIn('recuaram', report(prior + list(frame(4))))

    def test_v2_product_only_and_partial(self):
        prior = [line.replace('S21STORE1', 'S21STORE2') for line in frame(1, visible=0)]
        prior.append('S21STORE2 final n=1 product live=0 seen=0 try=0 up=0 reject=0 closeerr=0 errno=0')
        later = [line.replace('S21STORE1', 'S21STORE2') for line in frame(2, visible=0)]
        with_product = later + ['S21STORE2 final n=2 product live=1 seen=1 try=2 up=1 reject=0 closeerr=0 errno=0']
        result = report(prior + with_product)
        self.assertIn('Ficha remota / StoreKit · presente', result)
        self.assertIn('leituras 1 e 2', result)
        self.assertIn('2 tentativas TCP, 1 conexões', result)
        self.assertIn('Houve conexão', result)
        self.assertIn('incompleto', report(prior + later))
        self.assertIn('Amostra insuficiente', report(later))
        self.assertIn('Amostra insuficiente', report(list(frame(2)) + later))

    def test_sender_counters_replayed_and_incomplete(self):
        rows = ["S21STOREK final from=runningboard kill=1 term=2",
                "S21STOREK final from=other kill=0 term=1",
                "S21STOREK final from=PRIVATE kill=99 term=99"]
        result = report(rows + rows)
        self.assertIn("runningboard · SIGKILL 1 · SIGTERM 2", result)
        self.assertEqual(result.count("runningboard · SIGKILL"), 1)
        self.assertIn("S21STOREK incompleto", result)
        self.assertNotIn("PRIVATE", result)
        self.assertNotIn("S21STOREK", report(rows + ["S21STORE2 enabled interval=20"]))
        all_rows = [f"S21STOREK final from={g} kill=0 term=0" for g in ("runningboard","launchd","springboard","backboard","other")]
        self.assertNotIn("S21STOREK incompleto", report(all_rows))
        self.assertIn("Não identifica qual sinal causou a saída", report(all_rows))

    def test_new_boot(self):
        rows = list(frame(9,ui='5 3 1 0 51')) + ['S21STORE1 enabled interval=5'] + list(frame(1,visible=0))
        self.assertIn('não apareceu', report(rows))
        self.assertNotIn('errno 51', report(rows))
        self.assertIn('Amostra insuficiente', report(frame(0)))


if __name__ == '__main__':
    unittest.main()
