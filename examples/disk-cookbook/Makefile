.DEFAULT_GOAL := run

# This directory only groups the disk examples. Both targets print where to go;
# the paths are absolute so the commands work from any directory.
.PHONY: run setup

setup:
	@echo "Each example manages its own dependencies. Run one of:"
	@echo "  make -C $(CURDIR)/system-disk setup"
	@echo "  make -C $(CURDIR)/agentcbs-volume setup"

run:
	@echo "Choose a disk example and follow its README:"
	@echo "  $(CURDIR)/system-disk/README.md      declare the system disk size of a custom sandbox"
	@echo "  $(CURDIR)/agentcbs-volume/README.md  attach a persistent AgentCBS volume with a VolumeTemplate"
