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

    def test_new_boot(self):
        rows = list(frame(9,ui='5 3 1 0 51')) + ['S21STORE1 enabled interval=5'] + list(frame(1,visible=0))
        self.assertIn('não apareceu', report(rows))
        self.assertNotIn('errno 51', report(rows))
        self.assertIn('Amostra insuficiente', report(frame(0)))


if __name__ == '__main__':
    unittest.main()
