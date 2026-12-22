# SPDX-License-Identifier: Apache-2.0
# Built by ../build.py, which fetches ch32fun and passes its path as CH32FUN.
all : main.bin

TARGET := main
TARGET_MCU := CH32V203
TARGET_MCU_PACKAGE := CH32V203C8T6
ADDITIONAL_C_FILES := ../core/fanctl.c
# -Wextra would also apply to ch32fun's own source, which does not pass it;
# the host tests compile ../core with -Wextra -Wconversion -Werror.
EXTRA_CFLAGS := -I../core -Werror

include $(CH32FUN)/ch32fun.mk

clean : cv_clean
