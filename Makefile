.PHONY: install status uninstall test smoke doctor
install:   ; @./install.sh install
status:    ; @./install.sh status
uninstall: ; @./install.sh uninstall
test:      ; @python3 tests/test_skill.py && python3 tests/test_offline.py && python3 tests/test_examples.py
