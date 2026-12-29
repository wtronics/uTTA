/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.h
  * @brief          : Header for main.c file.
  *                   This file contains the common defines of the application.
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2024 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */

/* Define to prevent recursive inclusion -------------------------------------*/
#ifndef __MAIN_H
#define __MAIN_H


#ifdef __cplusplus
extern "C" {
#endif

/* Includes ------------------------------------------------------------------*/


#include "stm32f3xx_it.h"
#include "math.h"

/* Private includes ----------------------------------------------------------*/
#include <stdio.h>
#include <ctype.h>
#include <string.h>

#include "config_parameters.h"
#include "gpio_definition.h"
#include "build_defs.h"

#include "spi_func.h"
#include "gpio_func.h"
#include "dma_func.h"
#include "tim_func.h"
#include "adc_func.h"
#include "uart_func.h"

#include "ErrorCodes.h"
#include "rtc.h"
#include "w25qxx_littlefs.h"
#include "lfs.h"
#include "ad56x4.h"


/* Exported functions prototypes ---------------------------------------------*/
void Error_Handler(void);
void DoMeasurement(void);
uint8_t WriteBlockToFile(uint8_t ReadBlock, uint32_t TotalWrittenBlocks);

uint8_t WriteTemperaturesToFile(void);
void SampleClockHandler(void);

uint32_t MeasurementMemoryPrediction(void);
uint8_t CheckMemoryFileFit(void);


/* Private defines -----------------------------------------------------------*/

#define DEBUG_INIT
//#define DEBUG_LVL1
//#define ENABLE_FILE_TIME_DEBUG

#ifdef DEBUG_INIT
#define INIT_DBG(...) UART_printf(__VA_ARGS__)
#else
#define INIT_DBG(...)
#endif

#ifdef DEBUG_LVL1
#define DBG_LVL1(...) UART_printf(__VA_ARGS__)
#else
#define DBG_LVL1(...)
#endif


#ifdef ENABLE_FILE_TIME_DEBUG
#define LOG_SYS_TIME_TO_FILE(lfs_ptr, file_ptr, tag_str) do {                               \
    char _dbg_buf[64];                                                                      \
    const int _dbg_len = snprintf(                                                          \
        _dbg_buf, sizeof(_dbg_buf), "#D;%lu;%s;%d;%ld;%ld;\n",                              \
        static_cast<unsigned long>(GetTick()),                                              \
		(tag_str),																			\
        static_cast<int>(FlagMeasurementState),                                             \
        static_cast<long>(ADC_TotalBlocks),                                                 \
        static_cast<long>(Log_WrittenBlocks)                                                \
    );                                                                                      \
    if (_dbg_len > 0) {                                                                     \
        LFS_WRITE_STRING((lfs_ptr), (file_ptr), _dbg_buf);                                  \
    }                                                                                       \
} while (0)
#else
#define LOG_SYS_TIME_TO_FILE(lfs_ptr, file_ptr, tag_str) do { } while (0)
#endif


union ADC_conv{
  uint32_t ADC_Reg;
  uint16_t ADC_Val[2];
};


#ifdef __cplusplus
}
#endif

#endif /* __MAIN_H */
