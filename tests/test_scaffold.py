import os, unittest
class Scaffold(unittest.TestCase):
    def test_contract(self):
        self.assertTrue(os.path.exists("CONTRACT.md"))
if __name__=="__main__": unittest.main()
