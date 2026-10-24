import unittest
from pydantic import ValidationError
from app.mcp_server import SearchControls


class ComputeMcpTests(unittest.TestCase):
    def test_compute_controls_preserve_explicit_local_and_lan_selection(self):
        controls=SearchControls(workers=4,use_local=True,use_remote=True)
        self.assertEqual(controls.workers,4)
        self.assertTrue(controls.use_local);self.assertTrue(controls.use_remote)
        self.assertEqual(SearchControls(workers=0).workers,0)

    def test_invalid_worker_counts_and_disabled_all_resources_are_rejected(self):
        for values in ({'workers':-1},{'workers':62},{'workers':True},{'use_local':False,'use_remote':False}):
            with self.subTest(values=values),self.assertRaises(ValidationError):SearchControls(**values)


if __name__=='__main__':unittest.main()
