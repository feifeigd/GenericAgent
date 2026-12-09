@echo off
setlocal DisableDelayedExpansion

rem Tail-chain to the public launcher; avoid CALL's second argument expansion.
"%~dp0ga.cmd" %*
