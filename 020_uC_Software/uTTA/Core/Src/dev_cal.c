/*
 * dev_cal.c
 *
 *  Created on: Oct 15, 2024
 *      Author: wtronics
 */

#include "dev_cal.h"
#include "config_parameters.h"


CH_Cal ChannelCalibValues[MaxCalChannels];
int8_t CalAvailable = -1;		// -1 No Calibration available, 1 = Calibration available
const char *CalChannelNames[] = {"DIFF0", "DIFF1", "DIFF2", "DIFF3", 
								 "ADC_I",
								 "PA_00", "PA_01", "PA_02", "PA_03",
								 "PA_10", "PA_20","PA_30",
								 "DAC_ISEN", "DAC_SPARE", "DAC_OFF0", "DAC_OFF1"};

extern char LogWriteBfr[TX_BFR_SIZE];
extern volatile Timing_t SamplingTiming;

/**
  * @brief Write the whole calibration data array to the flash memory in the the "Cali.ucf"-file
    @param  lfs_t *	      lfs			Pointer to the littlefs file system struct
    @param  lfs_file_t *  file			Pointer to the littlefs file struct
    @returns none
*/
/**************************************************************************/
void Write_CalibrationToFlash(lfs_t *lfs, lfs_file_t *file){

	// Open the file and check if it is really available
	int LFS_ret = lfs_file_open(lfs, file, "Cali.ucf", LFS_O_WRONLY | LFS_O_CREAT | LFS_O_TRUNC);
	if (LFS_ret < 0){
		ErrorResponse(ERRC_SYSTEM_ERROR, ERST_FILE_NOT_FOUND);
		return;
	}

	// Write the data to the file
	LFS_ret = lfs_file_write(lfs, file, &ChannelCalibValues, sizeof(ChannelCalibValues));

	/* Close file */
	int close_ret = lfs_file_close(lfs, file);

  if (LFS_ret < 0 || close_ret < 0)
  {
    int err = (LFS_ret < 0) ? LFS_ret : close_ret;
    ErrorResponse(ERRC_FILE_SYSTEM, (uint8_t)(-err));
		return;
	}

	UART_printf("Calibration written\n");
}


/**
  * @brief Read the whole calibration data array from the flash memory into the uC memory
    @param  lfs_t *	      lfs			Pointer to the littlefs file system struct
    @param  lfs_file_t *  file			Pointer to the littlefs file struct
    @param  uint8_t		  SerialOut		Flag to switch on the detailed output to the serial port
    @returns none
*/
/**************************************************************************/
void Read_CalibrationFromFlash(lfs_t *lfs, lfs_file_t *file, uint8_t details){

	UART_printf("CALIBRATION_FILE: ");

	// Open the file and check if it is really available
	int LFS_ret = lfs_file_open(lfs, file, "Cali.ucf", LFS_O_RDONLY);
	if (LFS_ret < 0){
		UART_printf("NO_FILE\n");
		CalAvailable = -1;
		return;
	}
	UART_printf("Available\n");

	// read the file from the memory in one step
	LFS_ret = lfs_file_read(lfs, file, &ChannelCalibValues, sizeof(ChannelCalibValues));
	/* Close file */
	int close_ret = lfs_file_close(lfs, file);

  if (LFS_ret < 0 || close_ret < 0){
    int err = (LFS_ret < 0) ? LFS_ret : close_ret;
    ErrorResponse(ERRC_FILE_SYSTEM, (uint8_t)(-err));
    CalAvailable = -1;
		return;
	}

	CalAvailable = 1;
  if (details){
    for (uint8_t ValIdx = 0; ValIdx < MaxCalChannels; ValIdx++){
      UART_printf("%s,%f,%f,%f\n",
                  CalChannelNames[ValIdx],
                  ChannelCalibValues[ValIdx].Offset,
                  ChannelCalibValues[ValIdx].LinGain,
                  ChannelCalibValues[ValIdx].QuadGain);
		}
		UART_printf("#EOF\n");
	}
}

/**
  * @brief Write the calibration values from memory to a currently open measurement file into the file header
    @param  lfs_t *	      lfs			Pointer to the littlefs file system struct
    @param  lfs_file_t *  file			Pointer to the littlefs file struct
    @returns none
*/
/**************************************************************************/
int Write_CalibrationToFile(lfs_t *lfs, lfs_file_t *file){
	int LFS_ret = 0;
  char FileWriteBuff[96];

	if (CalAvailable > 0){
		for (uint8_t ValIdx = 0; ValIdx < MaxCalChannels; ValIdx++){
      snprintf(FileWriteBuff, sizeof(FileWriteBuff), "#CAL_%s;%f;%f;%f\n",
               CalChannelNames[ValIdx],
               ChannelCalibValues[ValIdx].Offset,
               ChannelCalibValues[ValIdx].LinGain,
               ChannelCalibValues[ValIdx].QuadGain);
      LFS_ret = LFS_WRITE_STRING(lfs, file, FileWriteBuff);
    }
  }
  else{
    for (uint8_t ValIdx = 0; ValIdx < MaxCalChannels; ValIdx++){
      snprintf(FileWriteBuff, sizeof(FileWriteBuff), "#CAL_%s;-1.0;-1.0;-1.0\n",
               CalChannelNames[ValIdx]);
      LFS_ret = LFS_WRITE_STRING(lfs, file, FileWriteBuff);
    }
  }

  snprintf(FileWriteBuff, sizeof(FileWriteBuff), "#ISEN;%f\n", DAC_SetVal[CH_ISEN]);
  LFS_ret = LFS_WRITE_STRING(lfs, file, FileWriteBuff);

  snprintf(FileWriteBuff, sizeof(FileWriteBuff), "#VOFFS0;%f\n", DAC_SetVal[CH_VOffs0]);
  LFS_ret = LFS_WRITE_STRING(lfs, file, FileWriteBuff);

  snprintf(FileWriteBuff, sizeof(FileWriteBuff), "#VOFFS1;%f\n", DAC_SetVal[CH_VOffs1_3]);
  LFS_ret = LFS_WRITE_STRING(lfs, file, FileWriteBuff);

	return LFS_ret;
}


/**************************************************************************/
/*!
    @brief  Writes the file header with all information to the file
    @param none
    @returns none
*/
/**************************************************************************/
int8_t WriteFileHeaderToFile(lfs_t *lfs, lfs_file_t *file){
	int8_t LFS_ret = 0;
	/* Writing text */
	RTC_TimeTypeDef Time;
	RTC_DateTypeDef Date;
	RTC_read_date(&Date);
	RTC_read_time(&Time);

	snprintf(LogWriteBfr, TX_BFR_SIZE, "FileVersion;" UMF_FILEVERSION "\n");
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	snprintf(LogWriteBfr, TX_BFR_SIZE, "Device;" UTTA_OWNER ", SN" UTTA_SERIAL_NO "\n");
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

#if ADC_LOG_FORMAT == ADC_LOG_FMT_DECIMAL
	EvalLFSError(LFS_WRITE_STRING(lfs, file, "Format;DEC;\n"));
#elif ADC_LOG_FORMAT == ADC_LOG_FMT_HEX4
	EvalLFSError(LFS_WRITE_STRING(lfs, file, "Format;HEX;\n"));
#elif ADC_LOG_FORMAT == ADC_LOG_FMT_BASE64
	EvalLFSError(LFS_WRITE_STRING(lfs, file, "Format;BASE64;\n"));
#endif

	/*
	 * Write the four measurement note slots.
	 * Each slot is written exactly once, including empty slots; an empty
	 * value means that the note line was not provided or was cleared.
	 *
	 * Writing the prefix, content, and newline separately avoids using
	 * LogWriteBfr for a 64-byte note, since its capacity is independent
	 * of the SCPI receive buffer capacity. The SCPI callback rejects all
	 * semicolons and line breaks so the UMF field structure is preserved.
	 * Place these records before the ADC column header, which marks the
	 * transition from metadata to measurement samples.
	 */
	for (uint8_t note_idx = 0; note_idx < 4; ++note_idx){
		snprintf(LogWriteBfr, TX_BFR_SIZE, "Note%d;%s\n", note_idx, MeasurementNote[note_idx]);
		EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));
	}

	Write_CalibrationToFile(lfs, file);

	for (uint8_t ch = 0; ch < 3; ++ch){
		snprintf(LogWriteBfr, TX_BFR_SIZE, "CH%u Name;%s;%f;%f;%f;%d\n",
             (unsigned)(ch + 1U),
             Channels[ch].CH_Name,
             Channels[ch].CH_Offs,
             Channels[ch].CH_LinGain,
             Channels[ch].CH_QuadGain,
             Channels[ch].CalStatus);
	  EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));
	}

	snprintf(LogWriteBfr, TX_BFR_SIZE, "StartTime;%02d:%02d:%02d\n",
           Time.RTC_Hours, Time.RTC_Minutes, Time.RTC_Seconds);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	snprintf(LogWriteBfr, TX_BFR_SIZE, "StartDate;%02d.%02d.%04d\n",
           Date.RTC_Date, Date.RTC_Month, ((uint16_t)Date.RTC_Year) + 2000U);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	//sprintf(LogWriteBfr,"Tsamp,fast;%lu\n",SamplingTiming.FastSampleTime);
	//EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	//sprintf(LogWriteBfr,"Tsamp,low;%lu\n",SamplingTiming.FastSampleTime<<SamplingTiming.MaxTimeMultiplier);
	//EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

    snprintf(LogWriteBfr, TX_BFR_SIZE, "Samples/Decade;%u\n", ADC_BFR_SIZE);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	//sprintf(LogWriteBfr,"Max. Divider;%lu\n",SamplingTiming.MaxTimeMultiplier);
	//EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	snprintf(LogWriteBfr, TX_BFR_SIZE, "T_Preheat;%lu\n", SamplingTiming.PreHeatingTime / 1000UL);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	snprintf(LogWriteBfr, TX_BFR_SIZE, "T_Heat;%lu\n", SamplingTiming.HeatingTime / 1000UL);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	snprintf(LogWriteBfr, TX_BFR_SIZE, "T_Cool;%lu\n", SamplingTiming.CoolingTime / 1000UL);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	EvalLFSError(LFS_WRITE_STRING(lfs, file, "ADC1;ADC2;ADC3;ADC4\n"));

	return LFS_ret;
}


/**************************************************************************/
/*!
    @brief  Writes the file header with all information to the file
    @param none
    @returns none
*/
/**************************************************************************/
int8_t WriteFileFooterToFile(lfs_t *lfs, lfs_file_t *file, int32_t CoolingStartBlock, int32_t TotalBlocks){
	RTC_TimeTypeDef Time;
	int8_t LFS_ret = 0;
	snprintf(LogWriteBfr, TX_BFR_SIZE, "Cooling Start Block;%ld\nTotal Blocks;%ld\n",
           (long)CoolingStartBlock, (long)TotalBlocks);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));

	RTC_read_time(&Time);

	snprintf(LogWriteBfr, TX_BFR_SIZE, "Finished;%02u:%02u:%02u\nEnd of Log\n",
           Time.RTC_Hours, Time.RTC_Minutes, Time.RTC_Seconds);
	EvalLFSError(LFS_WRITE_STRING(lfs, file, LogWriteBfr));
	return LFS_ret;
}
