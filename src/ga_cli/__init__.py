'''
GenericAgent CLI 命令包

作为包导入时，自动从根 ga.py 加载核心类(GenericAgentHandler 等)
以 python -m ga_cli 运行时, 进入 CLI 命令模式
'''

import importlib.util
import sys
from os import path

_PROJECT_ROOT = path.dirname(path.dirname(path.abspath(__file__)))
# print('_PROJECT_ROOT=', _PROJECT_ROOT)
if not _PROJECT_ROOT in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# 从 根 ga.py 重新导出核心符号 agentmain.py 等依赖
_root_ga = path.join(_PROJECT_ROOT, 'ga.py')
if path.exists(_root_ga):
    _spec = importlib.util.spec_from_file_location('_ga_root', _root_ga)
    if _spec:
        _mod = importlib.util.module_from_spec(_spec)
        # 目标代码执行时，__name__ 是 '_ga_root'
        sys.modules['_ga_root'] = _mod
        if _spec.loader:
            _spec.loader.exec_module(_mod)
        # 公开导出, 重新从本模块导出
        _EXPORT_NAMES = [
            'BaseHandler',
            'code_run',
            'consume_file',
            'format_error',
            'GenericAgentHandler',
            'get_global_memory',
            'script_dir',   # from ga_cli import script_dir
            'SetOutcome',
            'smart_format',
        ]
        for _name in _EXPORT_NAMES:
            if hasattr(_mod, _name):
                globals()[_name] = getattr(_mod, _name)
        __all__ = [n for n in _EXPORT_NAMES if hasattr(_mod, n)]

# print('__all__=', __all__)
