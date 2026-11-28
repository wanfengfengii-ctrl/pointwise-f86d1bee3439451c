"""统一核验入口：先跑完整 unittest 回归（含核对交件业务断言），再跑链路演示。

任一步失败即以非零退出，供运行清单 verify 使用。
"""
import sys
import unittest

from check_project import main as run_regression
from review_lab import ReviewedFlowProbe


def main():
    if run_regression() != 0:
        return 1
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReviewedFlowProbe)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        print('REVIEWED FLOW DEMO FAILED')
        return 1
    print('REVIEWED FLOW DEMO PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
