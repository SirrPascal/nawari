COMPONENT ?= monitoring
export COMPONENT
.PHONY: deploy status rollback logs
deploy status rollback logs:
	@python3 scripts/deployment.py $@
