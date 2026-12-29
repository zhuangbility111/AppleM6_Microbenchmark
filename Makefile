# Builds build/m6bench from core/, the hand-written tests of the groups (*.c, *.s) and the tests that
# core/m6gen.py generates from <group>/<area>.gen.py. `make check` runs the self-check of the framework.
CC      := clang
# A newer clang, for SME2 (the system's assembler does not know it) and for a second compiled version of the
# HPC kernels. Without it these tests are left out.
NEW_CC  := $(wildcard /opt/homebrew/opt/llvm/bin/clang)
PYTHON  := /usr/bin/python3
# one deployment target for both compilers, or the linker complains
CFLAGS  := -std=c11 -O2 -g -Wall -Wextra -Icore -mmacosx-version-min=13.3 -MMD -MP
LDLIBS  := -framework CoreFoundation -framework IOKit
# Without the alignment, the speed of a compiled kernel would depend on where it lies in the program, that is on the size of
# everything linked before it (a loop over a row of a sparse matrix can take half as long again).
KFLAGS     := -O3 -ffast-math -mcpu=apple-m1 -falign-functions=64
NEW_KFLAGS := -O3 -ffast-math -mcpu=apple-m5 -falign-functions=64
BUILD   := build
GROUPS  := incore memory kernels

GEN     := $(wildcard $(addsuffix /*.gen.py,$(GROUPS)))
ifeq ($(NEW_CC),)
GEN     := $(filter-out $(addsuffix /sme%.gen.py,$(GROUPS)),$(GEN))
$(warning no SME2-capable clang found, leaving out the sme tests)
endif
SRC     := $(filter-out kernels/compiled.c,$(wildcard core/*.c core/*.s $(addsuffix /*.c,$(GROUPS)) $(addsuffix /*.s,$(GROUPS))))
OBJ     := $(patsubst %,$(BUILD)/obj/%.o,$(SRC)) \
           $(patsubst %.gen.py,$(BUILD)/obj/gen/%.c.o,$(GEN)) $(patsubst %.gen.py,$(BUILD)/obj/gen/%.s.o,$(GEN)) \
           $(BUILD)/obj/kernels/compiled.system.o $(if $(NEW_CC),$(BUILD)/obj/kernels/compiled.new.o)
# Everything depends on the Makefile, on the headers it includes (-MMD) and on the list of sources, so that a
# changed option, a changed header or a deleted file cannot leave old code in the program.
STAMP   := $(BUILD)/sources.txt
CHECK   := $(patsubst %,$(BUILD)/obj/%.o,$(filter-out core/main.c,$(wildcard core/*.c core/*.s)) $(wildcard check/*.c check/*.s))

.PHONY: all check list clean FORCE
.SECONDARY: $(patsubst %.gen.py,$(BUILD)/gen/%.c,$(GEN)) $(patsubst %.gen.py,$(BUILD)/gen/%.s,$(GEN))

all: $(BUILD)/m6bench

$(STAMP): FORCE
	@mkdir -p $(@D)
	@echo '$(sort $(OBJ) $(CHECK))' | cmp -s - $@ || echo '$(sort $(OBJ) $(CHECK))' > $@

$(BUILD)/m6bench: $(OBJ) $(STAMP)
	$(CC) $(CFLAGS) -o $@ $(OBJ) $(LDLIBS)

$(BUILD)/m6check: $(CHECK) $(STAMP)
	$(CC) $(CFLAGS) -o $@ $(CHECK) $(LDLIBS)

check: $(BUILD)/m6bench $(BUILD)/m6check
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest discover -s check -p 'test_*.py'
	$(BUILD)/m6bench --verify
	$(BUILD)/m6check --tier S
	$(BUILD)/m6check --tier P
	$(BUILD)/m6check --tier E
	$(BUILD)/m6check --tier E --e-mode fill

# generated tests (these two rules must stay ahead of the general ones below)
$(BUILD)/gen/%.c $(BUILD)/gen/%.s: %.gen.py core/m6gen.py Makefile
	@mkdir -p $(@D)
	PYTHONPATH=core PYTHONDONTWRITEBYTECODE=1 $(PYTHON) $< $(BUILD)/gen/$*

# the compiled kernels, once with every compiler; its major version goes into the test names
define compile_kernels
	@mkdir -p $(@D)
	$(1) $(filter-out -O2,$(CFLAGS)) $(2) -DM6_KFLAGS='"$(2)"' \
	    -DM6_COMPILER='"clang$(shell $(1) -dumpversion | cut -d. -f1)"' -c -o $@ $<
endef
$(BUILD)/obj/kernels/compiled.system.o: kernels/compiled.c Makefile
	$(call compile_kernels,$(CC),$(KFLAGS))
$(BUILD)/obj/kernels/compiled.new.o: kernels/compiled.c Makefile
	$(call compile_kernels,$(NEW_CC),$(NEW_KFLAGS))

$(BUILD)/obj/gen/%.o: $(BUILD)/gen/% Makefile
	@mkdir -p $(@D)
	$(if $(filter sme%.s,$(notdir $<)),$(NEW_CC),$(CC)) $(CFLAGS) -c -o $@ $<

# hand-written sources
$(BUILD)/obj/%.o: % Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c -o $@ $<

list: $(BUILD)/m6bench
	@$(BUILD)/m6bench --list

clean:
	rm -rf $(BUILD)

-include $(OBJ:.o=.d) $(CHECK:.o=.d)
