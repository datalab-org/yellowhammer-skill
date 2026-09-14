.PHONY: install status uninstall test smoke doctor
install:   ; @./install.sh install
status:    ; @./install.sh status
uninstall: ; @./install.sh uninstall
test:      ; @python3 tests/test_skill.py
smoke:     ; @./tests/smoke.sh
doctor:    ; @./tests/smoke.sh --read-only
