/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.c
  * @brief          : Main program body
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
/* Includes ------------------------------------------------------------------*/
#include <main.hpp>
#include "Vrekrer_scpi_parser.hpp"
#include "MAX6675.h"
#include "SCPI_server.h"
#include "dev_cal.h"
#include <cstring>

/* Private function prototypes -----------------------------------------------*/

W25QXX_HandleTypeDef w25qxx;

lfs_file_t file;
lfs_t littlefs;

char LogWriteBfr[TX_BFR_SIZE];
uint32_t ADC_Buffer12[ADC_BFR_BLOCKS * ADC_BFR_SIZE] __attribute__((aligned(4)));
uint32_t ADC_Buffer34[ADC_BFR_BLOCKS * ADC_BFR_SIZE] __attribute__((aligned(4)));

volatile uint8_t ADC_PGA_Setting[ADC_BFR_BLOCKS];
volatile int32_t ADC_TotalBlocks = 0;
volatile int32_t ADC_CoolingStartBlock = 0;
PGA_t PGA_Gains = {PGA_DEF_GAIN, PGA_DEF_GAIN, PGA_DEF_GAIN};
volatile Timing_t SamplingTiming = {
    ADC_DEF_SAMPLETIME, 0.0f, ADC_MAX_MULTIPLIER,
    ADC_MAX_SAMPLERATE << ADC_MAX_MULTIPLIER, ADC_MAX_MULTIPLIER,
    MEAS_DEF_PREHEATING_TIME, MEAS_DEF_HEATING_TIME, MEAS_DEF_COOLING_TIME,
    TEST_DEF_SAMPLE_TIME
};

uint32_t Meas_RunTime = 0;
uint8_t Error_BlinkCtr = 0;
uint32_t Meas_StartTime = 0;
int16_t Temp_TypeK_Eights[MAX_TC_DEVICES];
float Temp_TypeK[MAX_TC_DEVICES];

volatile int GlobalWriteErrorFlag = 0;
int FlashMemoryAvailable = 0;

volatile MeasurementStates_t FlagMeasurementState = Meas_State_Idle;

DeviceModes_t OperatingMode = Mode_Normal;
char DUT_Name[MAX_DUT_NAME_LENGTH] = {"DUT.umf"};

CH_Def Channels[4] = { 	{"Driver"  , 0, -2600, 0},
						{"Monitor1", 0, -2600, 0},
						{"Monitor2", 0, -2600, 0},
						{"Spare"   , 0, -2600, 0}};

char MeasurementNote[MEAS_NOTE_LINES][MEAS_NOTE_LINE_LENGTH + 1] = {};

char TxBuffer[TX_BFR_SIZE];
extern char RxBuffer_Stat[RX_BFR_SIZE];
extern uint8_t RxBuffer_DMA[RX_BFR_SIZE];

//SCPI Function Prototypes
extern SCPI_Parser my_instrument;

static int32_t Log_WrittenBlocks;

/**************************************************************************/
/*!
  * @brief  The application entry point.
  * @retval int
*/
int main(void)
{
  /* MCU Configuration--------------------------------------------------------*/
  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_SYSCFG);
  LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_PWR);

  /* System interrupt init*/
  NVIC_SetPriorityGrouping(NVIC_PRIORITYGROUP_0);

  /* Configure the system clock */
  SystemClock_Config();

  // Initialize the timer for 1 ms intervals
  SysTick_Config(SystemCoreClock / 1000U);

  //LL_SYSTICK_EnableIT();
  LL_mDelay(500);

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_RTC_Init();
  MX_DMA_Init();
  MX_USART2_UART_Init();
  MX_ADC3_Init();
  MX_ADC4_Init();
  MX_SPI3_Init();
  MX_TIM1_Init();
  MX_ADC1_Init();
  MX_ADC2_Init();

  Init_MAX6675();

  RTC_DateTypeDef StartupDate;
  RTC_read_date(&StartupDate);
  if (StartupDate.RTC_Year == 0){
	  RTC_write_date_fmt(BUILD_YEAR, BUILD_MONTH, BUILD_DAY, 1);
	  RTC_write_time_fmt(BUILD_HOUR, BUILD_MIN, BUILD_SEC);
  }

  Enable_ADC_Clock();

  LL_GPIO_ResetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin);
  LL_GPIO_ResetOutputPin(PWSTG_EN_DO_GPIO_Port, PWSTG_EN_DO_Pin);

  // needs some tweaking to get the hashes free from overlaps and collisions
  my_instrument.hash_magic_number = 53; //Default value = 37
  my_instrument.hash_magic_offset = 3;  //Default value = 7
  Init_SCPI_server();

  my_instrument.PrintDebugInfo(USART2, 0);

  uint32_t TotalMem = 0;

  if (w25qxx_init(&w25qxx, SPI3, FLASH_SPI_CS_GPIO_Port, FLASH_SPI_CS_Pin) == W25QXX_Ok){
	  INIT_DBG("Manufacturer       = 0x%2x\n", w25qxx.manufacturer_id);
	  INIT_DBG("Device             = 0x%4x\n", w25qxx.device_id);
	  INIT_DBG("Block size         = 0x%04x (%lu)\n", w25qxx.block_size, w25qxx.block_size);
	  INIT_DBG("Block count        = 0x%04x (%lu)\n", w25qxx.block_count, w25qxx.block_count);
      INIT_DBG("Total size (in kB) = 0x%04x (%lu)\n",
             (w25qxx.block_count * w25qxx.block_size) / 1024U,
             (w25qxx.block_count * w25qxx.block_size) / 1024U);

	  EvalLFSError(w25qxx_littlefs_init(&w25qxx));
	  lfs_mem_size(&littlefs, "/", &TotalMem);
	  DBG_LVL1("Total size used memory = %lu bytes\n", TotalMem);
	  DBG_LVL1("Total size used blocks = %lu blocks, %lu bytes\n", lfs_fs_size(&littlefs), lfs_fs_size(&littlefs) * 0xffff);

	  Read_CalibrationFromFlash(&littlefs, &file, 0);
	  FlashMemoryAvailable = 1;
  }
  else{
	  ErrorResponse(ERRC_SYSTEM_ERROR, ERST_NO_FLASH_MEMORY);
	  FlashMemoryAvailable = -1;
  }

  AD56x4_Init(&ChannelCalibValues[DAC_Ch_ISEN]);
  AD56x4_SetDefaultOutput();

  UART_printf("RTC Time: ");
  print_RTC_DateTime(0, 0);
  UART_printf("\n");

  uint32_t LastTempMeasure = GetTick();

  while (1)
  {
	  char *message = my_instrument.GetMessage(USART2, RxBuffer_Stat, "\n");
	  if (message != NULL) {
		  if (my_instrument.comm_mode == CommMode_SCPI){
			  my_instrument.Execute(message, USART2);
		  }else{
			  FileUpload_SerialToFile(message);
		  }
	  }
	  DoMeasurement();

	  if (GetTick() > LastTempMeasure){		// Measurement is running
		  LastTempMeasure += MEASURE_TEMP_UPDATE_TIME;

		  for (uint8_t TKidx = 0; TKidx < MAX_TC_DEVICES; TKidx++){
			  Temp_TypeK_Eights[TKidx] = Read_TC_Eighths(TKidx);
			  Temp_TypeK[TKidx] = MAX_TC_EighthsToFloat(Temp_TypeK_Eights[TKidx]);
		  }

		  if (FlagMeasurementState){
			  LL_GPIO_SetOutputPin(ACTIVE_LED_DO_GPIO_Port, ACTIVE_LED_DO_Pin);
			  LL_GPIO_TogglePin(STATUS_LED_DO_GPIO_Port, STATUS_LED_DO_Pin);
		  }
		  else{
			  LL_GPIO_ResetOutputPin(ACTIVE_LED_DO_GPIO_Port, ACTIVE_LED_DO_Pin);
			  LL_GPIO_ResetOutputPin(STATUS_LED_DO_GPIO_Port, STATUS_LED_DO_Pin);
		  }

		  if (ErrorTotalCount > 0){
			  if (Error_BlinkCtr < (2U * ErrorTotalCount)){
				  LL_GPIO_TogglePin(ERROR_LED_DO_GPIO_Port, ERROR_LED_DO_Pin);
			  }else{
				  LL_GPIO_ResetOutputPin(ERROR_LED_DO_GPIO_Port, ERROR_LED_DO_Pin);
			  }
			  Error_BlinkCtr++;

			  if (Error_BlinkCtr >= (2U * ErrorTotalCount + 5U)){	// Reset for a new blink sequence
				  Error_BlinkCtr = 0;
			  }
		  }else{	// No Errors, no LED
			  LL_GPIO_ResetOutputPin(ERROR_LED_DO_GPIO_Port, ERROR_LED_DO_Pin);
		  }
	  }
  }
}

/**************************************************************************/
/*!
    @brief  State machine that controls the measurement
    @param none
    @returns none
*/
/**************************************************************************/
void DoMeasurement(void)
{
	static uint32_t MeasurementStartTime;		// holds the start time of the measurement
	static uint32_t MeasurementNextStepTime;	// the time when the next timestep will be done (roughly)
	static uint8_t ADC_BufferReadBlock;

	static uint32_t NextOutput;
	union ADC_conv adc_val;
	int16_t ADC_BFR_idx;
	bool PrintLastADC = false;
	RTC_TimeTypeDef Time;
	int LFS_ret = 0;
	int close_ret = 0;

	switch (FlagMeasurementState){
	case Meas_State_Init:					// check for the flag to start the measurement
		ADC_TotalBlocks = 0;
		ADC_CoolingStartBlock = 0;
		ADC_BufferReadBlock = 0;
		Log_WrittenBlocks = 0;
    	GlobalWriteErrorFlag = 0;
		NextOutput = GetTick();

		if (FlashMemoryAvailable <= 0){	// no flash memory is attached to save measurement data therefore the measurement is aborted
			ErrorResponse(ERRC_FILE_SYSTEM, ERST_NO_FLASH_MEMORY);
			FlagMeasurementState = Meas_State_Idle;
			break;
		}
		if (CalAvailable < 1){		// No valid calibration file was found therefore the measurement is aborted
			ErrorResponse(ERRC_SYSTEM_ERROR, ERST_NO_CALIBRATION);
			FlagMeasurementState = Meas_State_Idle;
			break;
		}

		CheckMemoryFileFit();

		SetPGAGain(PGA_Gains.Cooling);
		for (uint8_t PGA_Idx = 0; PGA_Idx < ADC_BFR_BLOCKS; PGA_Idx++){
			ADC_PGA_Setting[PGA_Idx] = PGA_Gains.Set;
		}

		lfs_info existing_info;
		LFS_ret = lfs_stat(&littlefs, DUT_Name, &existing_info);
		if (LFS_ret >= 0){
			ErrorResponse(ERRC_FILE_SYSTEM, ERST_FILE_EXISTS);
			FlagMeasurementState = Meas_State_Idle;
			break;
		}
		LFS_ret = 0;

		LL_GPIO_SetOutputPin(PWSTG_PWR_EN_DO_GPIO_Port, PWSTG_PWR_EN_DO_Pin);		// turn on the power of the gate driver
		MeasurementNextStepTime = GetTick() + 20U;		// Add a delay of 20ms to allow the gate driver power to settle
		FlagMeasurementState = Meas_State_GDPowerCheck;
		break;

	case Meas_State_GDPowerCheck:
		if (GetTick() < MeasurementNextStepTime) break;

#ifdef EARLY_HW_POWER_BOARD
		if (LL_GPIO_IsInputPinSet(PWSTG_PGOOD_DI_GPIO_Port, PWSTG_PGOOD_DI_Pin))
#else
		if (!LL_GPIO_IsInputPinSet(PWSTG_PGOOD_DI_GPIO_Port, PWSTG_PGOOD_DI_Pin))
#endif
		{
			ErrorResponse(ERRC_SYSTEM_ERROR, ERST_GATEDRV_UVLO);
			FlagMeasurementState = Meas_State_Deinit;
			break;
		}

		FlagMeasurementState = Meas_State_InitMeasFile;	// Set the step for the StateMachine to the next step
		break;

	case Meas_State_InitMeasFile:
			Meas_StartTime = GetTick();

			LFS_ret = lfs_file_open(&littlefs, &file, DUT_Name, LFS_O_WRONLY | LFS_O_CREAT | LFS_O_TRUNC);
			EvalLFSError(LFS_ret);
			if (LFS_ret < 0){
				ErrorResponse(ERRC_FILE_SYSTEM, (uint8_t)(-LFS_ret));
				FlagMeasurementState = Meas_State_Idle;
				break;
			}

			WriteFileHeaderToFile(&littlefs, &file);

			LOG_SYS_TIME_TO_FILE(&littlefs, &file, "H");

			MeasurementStartTime = GetTick();
			MeasurementNextStepTime = MeasurementStartTime + SamplingTiming.PreHeatingTime;
			NextOutput = MeasurementStartTime + MEASURE_DATA_UPDATE_TIME;

			Setup_TIM1(TIM_Mode_Normal);

			SamplingTiming.SetMultiplier = SamplingTiming.MaxTimeMultiplier;
			SamplingTiming.SetSampleTime = (SamplingTiming.FastSampleTime << SamplingTiming.SetMultiplier);
			CalcADCSamplingSettings(SamplingTiming.SetSampleTime);

			Init_ADC_DMA(ADC1_DIODE1_PGA_IN_AI_CH, ADC2_DIODE2_IN_AI_CH,
						ADC3_DIODE2_IN_AI_CH, ADC4_CURRENT_IN_AI_CH,
						(uint32_t)&ADC_Buffer12, (uint32_t)&ADC_Buffer34);

			ENABLE_TIMER;

			FlagMeasurementState = Meas_State_Preheating;
			break;

	case Meas_State_Preheating:
		if (GetTick() < MeasurementNextStepTime) break;

		if (SamplingTiming.HeatingTime > 0){		// check if this is a real measurement or just a calibration run
			LL_GPIO_SetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin); // Enable the output of the Main Power Supply
			MeasurementNextStepTime += SamplingTiming.HeatingTime;
			FlagMeasurementState = Meas_State_PrepHeating;
		}else{		// Just a calibration measurement
			FlagMeasurementState = Meas_State_Deinit;
			ADC_CoolingStartBlock = -1;
		}
		break;

	case Meas_State_Heating:
#ifdef EARLY_HW_POWER_BOARD
		if (LL_GPIO_IsInputPinSet(PWSTG_PGOOD_DI_GPIO_Port, PWSTG_PGOOD_DI_Pin))
#else
		if (!LL_GPIO_IsInputPinSet(PWSTG_PGOOD_DI_GPIO_Port, PWSTG_PGOOD_DI_Pin))
#endif
		{
			ErrorResponse(ERRC_SYSTEM_ERROR, ERST_GATEDRV_UVLO);
			FlagMeasurementState = Meas_State_Deinit;
			break;
		}

		if (GetTick() < MeasurementNextStepTime) break;

		SamplingTiming.SetMultiplier = 0;
		SamplingTiming.SetSampleTime = SamplingTiming.FastSampleTime;
		CalcADCSamplingSettings(SamplingTiming.SetSampleTime);

		MeasurementNextStepTime += SamplingTiming.CoolingTime;
		FlagMeasurementState = Meas_State_PrepCooling;
		break;

	case Meas_State_Cooling:
		LL_GPIO_ResetOutputPin(PWSTG_PWR_EN_DO_GPIO_Port, PWSTG_PWR_EN_DO_Pin);
		if (GetTick() < MeasurementNextStepTime) break;

		FlagMeasurementState = Meas_State_Deinit;
		break;
		
	case Meas_State_Deinit:					// cooling time is over, stop the whole system
		DISABLE_TIMER;												// Disable the timer, to stop the ADC
		Deinit_ADC();
		LL_GPIO_ResetOutputPin(PWSTG_EN_DO_GPIO_Port, PWSTG_EN_DO_Pin);		// Disable the powerstage to shut down the heating current
		LL_GPIO_ResetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin);			// Disable the power supply to minimize parasitic effects through the hot powerstage
		FlagMeasurementState = Meas_State_CloseLog;					// Tell the logging routine to write all data including the last block
		/* fall through */

	case Meas_State_CloseLog:
		// Write the rest of the buffer
		do{
			ADC_BufferReadBlock = Log_WrittenBlocks % ADC_BFR_BLOCKS;
			WriteBlockToFile(ADC_BufferReadBlock, Log_WrittenBlocks);
			Log_WrittenBlocks++;
		}while(Log_WrittenBlocks <= ADC_TotalBlocks);

		LOG_SYS_TIME_TO_FILE(&littlefs, &file,"F");
		WriteFileFooterToFile(&littlefs, &file, ADC_CoolingStartBlock, ADC_TotalBlocks);
		LFS_ret = lfs_file_sync(&littlefs, &file);
		EvalLFSError(LFS_ret);
		close_ret = lfs_file_close(&littlefs, &file);
		EvalLFSError(close_ret);

		if (LFS_ret < 0 || close_ret < 0){
			int err = (LFS_ret < 0) ? LFS_ret : close_ret;
			ErrorResponse(ERRC_FILE_SYSTEM, (uint8_t)(-err));
		}

		ADC_CoolingStartBlock = 0;
		Log_WrittenBlocks = 0;
		RTC_read_time(&Time);
		UART_printf("Measurement completed!\n");
		FlagMeasurementState = Meas_State_Idle;
		break;

	case Test_State_Init:					// check for the flag to start the calibration
		if (FlashMemoryAvailable <= 0){
			ErrorResponse(ERRC_FILE_SYSTEM, ERST_NO_FLASH_MEMORY);
			FlagMeasurementState = Meas_State_Idle;
			break;
		}

		LL_GPIO_SetOutputPin(PWSTG_PWR_EN_DO_GPIO_Port, PWSTG_PWR_EN_DO_Pin);		// Enable the gate driver supply
		LL_GPIO_SetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin);					// Enable the output of the Main Power Supply

		Setup_TIM1(TIM_Mode_Cal);

		SamplingTiming.SetMultiplier = SamplingTiming.MaxTimeMultiplier;
		SamplingTiming.SetSampleTime = (SamplingTiming.FastSampleTime << SamplingTiming.SetMultiplier);
		CalcADCSamplingSettings(SamplingTiming.SetSampleTime);

		Init_ADC_DMA(ADC1_DIODE1_PGA_IN_AI_CH, ADC2_DIODE2_IN_AI_CH,
					ADC3_DIODE2_IN_AI_CH, ADC4_CURRENT_IN_AI_CH,
					(uint32_t)&ADC_Buffer12, (uint32_t)&ADC_Buffer34);

		ENABLE_TIMER;						// Enable the timer for ADC sample rate generation
		MeasurementStartTime = GetTick();	// Calculate the time when the next Measurement step shall be started
		MeasurementNextStepTime = MeasurementStartTime + SamplingTiming.TestSampleTime;
		FlagMeasurementState = Test_State_Cal;	// Set the step for the StateMachine to the next step

		break;

	case Test_State_Cal:
		if (GetTick() < MeasurementNextStepTime) break;

		MeasurementNextStepTime += SamplingTiming.TestSampleTime;
		PrintLastADC = true;
		break;

	case Test_State_DeInit:
		DISABLE_TIMER;									// Disable the timer, to stop the ADC
		Deinit_ADC();
		LL_GPIO_ResetOutputPin(PWSTG_EN_DO_GPIO_Port, PWSTG_EN_DO_Pin);		// Disable the powerstage to shut down the heating current
		LL_GPIO_ResetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin);			// Disable the power supply to minimize parasitic effects through the hot powerstage
		LL_GPIO_ResetOutputPin(PWSTG_PWR_EN_DO_GPIO_Port, PWSTG_PWR_EN_DO_Pin); // Disable the gate driver power supply

		FlagMeasurementState = Test_State_Exit;	 // Set the step for the StateMachine to the next step
		break;

	case Test_State_Exit:
		ADC_CoolingStartBlock = 0;
		Log_WrittenBlocks = 0;
		RTC_read_time(&Time);
		UART_printf("Measurement completed! \n");
		FlagMeasurementState = Meas_State_Idle;
		break;
		
	case Temp_State_Init:
	case Temp_State_Heat:
	case Temp_State_Settle:
	case Temp_State_Measure:
	case Temp_State_Deinit:
	default:
		break;
	}

	// Data logging loop
	if (FlagMeasurementState > Meas_State_InitMeasFile){
		if ((ADC_TotalBlocks > 0) && (Log_WrittenBlocks < ADC_TotalBlocks) && (FlagMeasurementState < Meas_State_CloseLog)){
			LD2_GPIO_Port->BSRR = LD2_Pin;
			LL_GPIO_SetOutputPin(DBG_IO3_GPIO_Port, DBG_IO3_Pin);
			LL_GPIO_ResetOutputPin(DBG_IO4_GPIO_Port, DBG_IO4_Pin);

			ADC_BufferReadBlock = Log_WrittenBlocks % ADC_BFR_BLOCKS;	// Calculate the virtual Block number
			if ((Log_WrittenBlocks + ADC_BFR_BLOCKS) < ADC_TotalBlocks ){
				//ErrorResponse(ERRC_SYSTEM_ERROR, ERST_ADC_BUFFER_OVERRUN);
			}

			if (WriteBlockToFile(ADC_BufferReadBlock, Log_WrittenBlocks)){
				Log_WrittenBlocks++;
			}else{
				ADC_TotalBlocks--;	// Some botch to fix the mysterious behaviour of 100 samples offset
				LL_GPIO_SetOutputPin(DBG_IO4_GPIO_Port, DBG_IO4_Pin);
			}

			LL_GPIO_ResetOutputPin(DBG_IO3_GPIO_Port, DBG_IO3_Pin);
			LD2_GPIO_Port->BRR = LD2_Pin;
		}

		if (GetTick() > NextOutput){		// Measurement is running
			if (OperatingMode == Mode_Normal){
				WriteTemperaturesToFile();
			}

			if ((GetTick() - NextOutput) < MEASURE_DATA_UPDATE_TIME){
				NextOutput += MEASURE_DATA_UPDATE_TIME;
      		}else{  // catch up with the timer
				NextOutput = GetTick() + MEASURE_DATA_UPDATE_TIME;
			}
			Meas_RunTime = GetTick() - Meas_StartTime;
			PrintLastADC = true;
		}
	}

	if (PrintLastADC){

		ADC_BFR_idx = (ADC_BFR_BLOCKS * ADC_BFR_SIZE - DMA1_Channel1->CNDTR) - 1U;
		if( ADC_BFR_idx < 1)
			ADC_BFR_idx = ADC_BFR_BLOCKS * ADC_BFR_SIZE - 1U;

		adc_val.ADC_Reg = ADC_Buffer12[(uint16_t)ADC_BFR_idx];
		uint16_t adc1 = adc_val.ADC_Val[0];
    	uint16_t adc2 = adc_val.ADC_Val[1];

		adc_val.ADC_Reg = ADC_Buffer34[(uint16_t)ADC_BFR_idx];
    	uint16_t adc3 = adc_val.ADC_Val[0];
    	uint16_t adc4 = adc_val.ADC_Val[1];

		uint8_t pga_block = PGA_Gains.Set;

		UART_printf("#M;%d;%u;%u;%u;%u;%u",
					FlagMeasurementState, pga_block,
					adc1, adc2, adc3, adc4);

		for (uint8_t TKidx = 0; TKidx < MAX_TC_DEVICES; TKidx++){
			UART_printf(";%.2f", Temp_TypeK[TKidx]);
		}
		UART_printf("\n");
	}

	if (LFS_ret < 0 || GlobalWriteErrorFlag != 0){
		GlobalWriteErrorFlag = 0;
		ErrorResponse(ERRC_SYSTEM_ERROR, ERST_FILE_WRITE_ERR);
	}
}

#if ADC_LOG_FORMAT == ADC_LOG_FMT_HEX4
static inline void WriteU16Hex4(char *dst, uint16_t val)
{
	static const char hex[] = "0123456789ABCDEF";
	dst[0] = hex[(val >> 12) & 0x0FU];
	dst[1] = hex[(val >> 8) & 0x0FU];
	dst[2] = hex[(val >> 4) & 0x0FU];
	dst[3] = hex[val & 0x0FU];
}
#elif ADC_LOG_FORMAT == ADC_LOG_FMT_BASE64
static void EncodeBase64_8Bytes(const uint8_t src[8], char dst[12])
{
	static constexpr char kB64[] =
		"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

	// Group 1: bytes 0..2 -> 4 chars
	const uint32_t g0 = (static_cast<uint32_t>(src[0]) << 16) |
	                    (static_cast<uint32_t>(src[1]) << 8)  |
	                     static_cast<uint32_t>(src[2]);
	dst[0] = kB64[(g0 >> 18) & 0x3FU];
	dst[1] = kB64[(g0 >> 12) & 0x3FU];
	dst[2] = kB64[(g0 >> 6)  & 0x3FU];
	dst[3] = kB64[ g0        & 0x3FU];

	// Group 2: bytes 3..5 -> 4 chars
	const uint32_t g1 = (static_cast<uint32_t>(src[3]) << 16) |
	                    (static_cast<uint32_t>(src[4]) << 8)  |
	                     static_cast<uint32_t>(src[5]);
	dst[4] = kB64[(g1 >> 18) & 0x3FU];
	dst[5] = kB64[(g1 >> 12) & 0x3FU];
	dst[6] = kB64[(g1 >> 6)  & 0x3FU];
	dst[7] = kB64[ g1        & 0x3FU];

	// Group 3: bytes 6..7 (2 bytes) -> 3 chars + '=' padding
	const uint32_t g2 = (static_cast<uint32_t>(src[6]) << 16) |
	                    (static_cast<uint32_t>(src[7]) << 8);
	dst[8]  = kB64[(g2 >> 18) & 0x3FU];
	dst[9]  = kB64[(g2 >> 12) & 0x3FU];
	dst[10] = kB64[(g2 >> 6)  & 0x3FU];
	dst[11] = '=';
}
#endif

static int WriteAdcBlockPayload(uint8_t ReadBlock, uint32_t TotalWrittenBlocks,
                                uint16_t Block_Start, uint16_t Block_End)
{
#if ADC_LOG_FORMAT == ADC_LOG_FMT_DECIMAL
	int LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#B;");
	utoa(TotalWrittenBlocks, LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#P;");
	utoa(ADC_PGA_Setting[ReadBlock], LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	union ADC_conv ADC_RegVal;
	for (uint16_t ADC_Idx = Block_Start; ADC_Idx < Block_End; ADC_Idx++) {
		ADC_RegVal.ADC_Reg = ADC_Buffer12[ADC_Idx];
		utoa(ADC_RegVal.ADC_Val[0], LogWriteBfr, 10);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";");

		utoa(ADC_RegVal.ADC_Val[1], LogWriteBfr, 10);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";");

		ADC_RegVal.ADC_Reg = ADC_Buffer34[ADC_Idx];
		utoa(ADC_RegVal.ADC_Val[0], LogWriteBfr, 10);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";");
		utoa(ADC_RegVal.ADC_Val[1], LogWriteBfr, 10);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");
	}
	return LFS_ret;

#elif ADC_LOG_FORMAT == ADC_LOG_FMT_HEX4
	int LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#B;");
	utoa(TotalWrittenBlocks, LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#P;");
	utoa(ADC_PGA_Setting[ReadBlock], LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	constexpr size_t kLineLen = 17U;
	size_t bfr_used = 0U;
	union ADC_conv ADC_RegVal;

	for (uint16_t ADC_Idx = Block_Start; ADC_Idx < Block_End; ADC_Idx++) {
		if ((bfr_used + kLineLen) > static_cast<size_t>(TX_BFR_SIZE)) {
			LFS_ret = lfs_file_write(&littlefs, &file, LogWriteBfr, bfr_used);
			bfr_used = 0U;
			if (LFS_ret < 0) {
				return LFS_ret;
			}
		}

		char *line = &LogWriteBfr[bfr_used];
		ADC_RegVal.ADC_Reg = ADC_Buffer12[ADC_Idx];
		WriteU16Hex4(&line[0], ADC_RegVal.ADC_Val[0]);
		WriteU16Hex4(&line[4], ADC_RegVal.ADC_Val[1]);

		ADC_RegVal.ADC_Reg = ADC_Buffer34[ADC_Idx];
		WriteU16Hex4(&line[8], ADC_RegVal.ADC_Val[0]);
		WriteU16Hex4(&line[12], ADC_RegVal.ADC_Val[1]);

		line[16] = '\n';
		bfr_used += kLineLen;
	}

	if (bfr_used > 0U) {
		LFS_ret = lfs_file_write(&littlefs, &file, LogWriteBfr, bfr_used);
	}
	return LFS_ret;

#elif ADC_LOG_FORMAT == ADC_LOG_FMT_BASE64
	int LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#B;");
	utoa(TotalWrittenBlocks, LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#P;");
	utoa(ADC_PGA_Setting[ReadBlock], LogWriteBfr, 10);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";\n");

	constexpr size_t kLineLen = 13U;	// 12 Base64 chars + '\n'
	size_t bfr_used = 0U;
	union ADC_conv ADC_RegVal;

	for (uint16_t ADC_Idx = Block_Start; ADC_Idx < Block_End; ADC_Idx++) {
		if ((bfr_used + kLineLen) > static_cast<size_t>(TX_BFR_SIZE)) {
			LFS_ret = lfs_file_write(&littlefs, &file, LogWriteBfr, bfr_used);
			bfr_used = 0U;
			if (LFS_ret < 0) {
				return LFS_ret;
			}
		}

		uint8_t raw[8];
		ADC_RegVal.ADC_Reg = ADC_Buffer12[ADC_Idx];
		raw[0] = static_cast<uint8_t>(ADC_RegVal.ADC_Val[0] & 0xFFU);
		raw[1] = static_cast<uint8_t>((ADC_RegVal.ADC_Val[0] >> 8) & 0xFFU);
		raw[2] = static_cast<uint8_t>(ADC_RegVal.ADC_Val[1] & 0xFFU);
		raw[3] = static_cast<uint8_t>((ADC_RegVal.ADC_Val[1] >> 8) & 0xFFU);

		ADC_RegVal.ADC_Reg = ADC_Buffer34[ADC_Idx];
		raw[4] = static_cast<uint8_t>(ADC_RegVal.ADC_Val[0] & 0xFFU);
		raw[5] = static_cast<uint8_t>((ADC_RegVal.ADC_Val[0] >> 8) & 0xFFU);
		raw[6] = static_cast<uint8_t>(ADC_RegVal.ADC_Val[1] & 0xFFU);
		raw[7] = static_cast<uint8_t>((ADC_RegVal.ADC_Val[1] >> 8) & 0xFFU);

		char *line = &LogWriteBfr[bfr_used];
		EncodeBase64_8Bytes(raw, line);
		line[12] = '\n';
		bfr_used += kLineLen;
	}

	if (bfr_used > 0U) {
		LFS_ret = lfs_file_write(&littlefs, &file, LogWriteBfr, bfr_used);
	}
	return LFS_ret;
#endif
}

uint8_t WriteBlockToFile(uint8_t ReadBlock, uint32_t TotalWrittenBlocks)
{
	uint16_t Block_Start = ReadBlock * ADC_BFR_SIZE;
	uint16_t Block_End = (ReadBlock + 1) * ADC_BFR_SIZE;
	uint16_t DMA_CurrentPos = (ADC_BFR_BLOCKS * ADC_BFR_SIZE) - DMA1_Channel1->CNDTR;

	if ((DMA_CurrentPos > Block_End) || (DMA_CurrentPos < Block_Start)) {
		LOG_SYS_TIME_TO_FILE(&littlefs, &file, "B");
		const int LFS_ret = WriteAdcBlockPayload(ReadBlock, TotalWrittenBlocks, Block_Start, Block_End);
		if (LFS_ret < 0) {
			GlobalWriteErrorFlag = 1;
		}
		return 1;
	}
	return 0;
}




/**************************************************************************/
/*!
  * @brief  Writes the latest measured temperatures to the logging file
  * @retval uint8_t 1 on completion (sets GlobalWriteErrorFlag on LFS error)
*/
/**************************************************************************/
uint8_t WriteTemperaturesToFile(void)
{
	int LFS_ret = 0;

	LOG_SYS_TIME_TO_FILE(&littlefs, &file, "T");

#if ADC_LOG_FORMAT == ADC_LOG_FMT_BASE64
	uint8_t raw[8] = {0};
	const uint8_t count = (MAX_TC_DEVICES < 4U) ? static_cast<uint8_t>(MAX_TC_DEVICES) : 4U;

	for (uint8_t TKidx = 0U; TKidx < count; TKidx++) {
		const uint16_t u = static_cast<uint16_t>(Temp_TypeK_Eights[TKidx]);
		raw[TKidx * 2U] = static_cast<uint8_t>(u & 0xFFU);
		raw[TKidx * 2U + 1U] = static_cast<uint8_t>((u >> 8) & 0xFFU);
	}

	char b64[12];
	EncodeBase64_8Bytes(raw, b64);

	char line[16];
	line[0] = '#';
	line[1] = 'T';
	line[2] = ';';
	memcpy(&line[3], b64, sizeof(b64));
	line[15] = '\n';

	LFS_ret = lfs_file_write(&littlefs, &file, line, sizeof(line));
	EvalLFSError(LFS_ret);
#else
	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "#T;");
	EvalLFSError(LFS_ret);

	for (uint8_t TKidx = 0U; TKidx < MAX_TC_DEVICES; TKidx++) {
		const float temp_c = MAX6675_EighthsToFloat(Temp_TypeK_Eights[TKidx]);
		snprintf(LogWriteBfr, TX_BFR_SIZE, "%.2f", temp_c);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, LogWriteBfr);
		EvalLFSError(LFS_ret);
		LFS_ret = LFS_WRITE_STRING(&littlefs, &file, ";");
		EvalLFSError(LFS_ret);
	}

	LFS_ret = LFS_WRITE_STRING(&littlefs, &file, "\n");
	EvalLFSError(LFS_ret);
#endif

	if (LFS_ret < 0) {
		GlobalWriteErrorFlag = 1;
	}
	return 1U;
}


/**************************************************************************/
/*!
    @brief  Function called by the sample clock timer when the preset number of repetitions elapsed
    @param  none
    @returns none
*/
/**************************************************************************/
void SampleClockHandler(void)
{

	ADC_TotalBlocks++;		// one more block written to memory
	ADC_PGA_Setting[ADC_TotalBlocks % ADC_BFR_BLOCKS] = PGA_Gains.Set;

	if (FlagMeasurementState == Meas_State_PrepCooling){				// time is over, system will switch to cooling phase
		SetPGAGain(PGA_Gains.Cooling);
		FlagMeasurementState = Meas_State_Cooling;					// switch to cooling
		ADC_CoolingStartBlock = ADC_TotalBlocks;					// save the block no when the cooling phase starts
	}

	if (FlagMeasurementState == Meas_State_Cooling){					// running the cooling phase
		LL_GPIO_ResetOutputPin(PWSTG_EN_DO_GPIO_Port, PWSTG_EN_DO_Pin);		// Disable the powerstage to shut down the heating current
		LL_GPIO_ResetOutputPin(PSU_EN_DO_GPIO_Port, PSU_EN_DO_Pin);			// Disable the power supply to minimize parasitic effects through the hot powerstage

		if (SamplingTiming.SetMultiplier < SamplingTiming.MaxTimeMultiplier){		// Calculate the new timer settings and load them if the timer still needs to slow down
		SamplingTiming.SetMultiplier++;
		SamplingTiming.SetSampleTime = (SamplingTiming.SetSampleTime << 1);
		CalcADCSamplingSettings(SamplingTiming.SetSampleTime);
		}
	}
	if (FlagMeasurementState == Meas_State_PrepHeating){
		SetPGAGain(PGA_Gains.Heating);
		LL_GPIO_SetOutputPin(PWSTG_PWR_EN_DO_GPIO_Port, PWSTG_PWR_EN_DO_Pin);	// turn on the power of the gate driver
		LL_GPIO_SetOutputPin(PWSTG_EN_DO_GPIO_Port, PWSTG_EN_DO_Pin);			// Enable the powerstage
		FlagMeasurementState = Meas_State_Heating;
	}

	return;
}

uint32_t MeasurementMemoryPrediction(void){

	uint32_t MemBytes = 1050U + 80U + 280U; //Initially there should be around 270 bytes for the file header and 80 bytes for the footer
	uint32_t MeasureTime = SamplingTiming.PreHeatingTime + SamplingTiming.HeatingTime + SamplingTiming.CoolingTime;	// all values in ms

	uint32_t TotalTempSamples = MeasureTime / MEASURE_DATA_UPDATE_TIME;	// Calculate the approximate number of temperature samples
	DBG_LVL1("Temp Samples %d\n", TotalTempSamples);

	uint32_t TempMeasBytes = TotalTempSamples * 29U;		// Add the number of bytes for temperature measurement. Each line holds up to 21bytes
	MemBytes += TempMeasBytes;
	DBG_LVL1("Temperature Measure Bytes %d\n", TempMeasBytes);

	uint32_t SampleTimeSlow = (SamplingTiming.FastSampleTime << SamplingTiming.MaxTimeMultiplier) / 8000U;
	if (SampleTimeSlow == 0U){
		SampleTimeSlow = 1U;
	}
	DBG_LVL1("Slow sample time %d ms\n", SampleTimeSlow);
#if ADC_LOG_FORMAT == ADC_LOG_FMT_DECIMAL
	uint32_t BytesPerBlock = (22U * ADC_BFR_SIZE) + 14U;		// assuming 22 bytes per line (20 characters + \r\n) + 14bytes for the block header
#elif ADC_LOG_FORMAT == ADC_LOG_FMT_HEX4
	uint32_t BytesPerBlock = (18U * ADC_BFR_SIZE) + 14U;		// 18 bytes per line (16 characters + \r\n) + 14bytes for the block header
#elif ADC_LOG_FORMAT == ADC_LOG_FMT_BASE64
	uint32_t BytesPerBlock = (14U * ADC_BFR_SIZE) + 14U;		// 14 bytes per line (12 characters + \r\n) + 14bytes for the block header
#endif
	DBG_LVL1("Bytes per Block  %d\n", BytesPerBlock);

	uint32_t TotalBlocks = MeasureTime / (SampleTimeSlow * ADC_BFR_SIZE);	// Calculate the total estimated number of blocks
	DBG_LVL1("Total Blocks %d\n", TotalBlocks);

	MemBytes += BytesPerBlock * TotalBlocks;	// Assuming the lowest sample rate this is the number of bytes over the whole measurement duration
	DBG_LVL1("Bytes in Blocks %d\n", BytesPerBlock * (TotalBlocks + ADC_MAX_MULTIPLIER));
	DBG_LVL1("Total bytes required %d\n", MemBytes);

	return MemBytes;
}

uint8_t CheckMemoryFileFit(void){
	uint32_t UsedMem = 0;
	lfs_mem_size(&littlefs, "/", &UsedMem);

    uint32_t TotalFlash = w25qxx.block_count * w25qxx.block_size;
    uint32_t FreeMem = (TotalFlash > UsedMem) ? (TotalFlash - UsedMem) : 0U;
	DBG_LVL1("Remaining Free Memory %lu\n",FreeMem);

	uint32_t NeededMem = MeasurementMemoryPrediction();

	if(FreeMem > NeededMem){
		DBG_LVL1("File fits into memory\n");
	}else{
		DBG_LVL1("File does not fit into memory!\n");
	}
	
	return (FreeMem > NeededMem) ? 1U : 0U;
}

/**************************************************************************/
/*!
  * @brief  This function is executed in case of error occurrence.
  * @retval None
*/
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1) {}
  /* USER CODE END Error_Handler_Debug */
}

#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
