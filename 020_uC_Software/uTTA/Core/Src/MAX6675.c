/*
 * MAX6675.c
 *
 *  Created on: Apr 24, 2023
 *      Author: wtronics
 */

#include "MAX6675.h"


/**************************************************************************/
/*!
    @brief  Initialization routine for MAX6675 Type K converters
    @param  none
    @returns none
*/
/**************************************************************************/
void Init_MAX6675(void){
	uint8_t i = 0;
	for(i=0;i<MAX_TC_DEVICES;i++){
		LL_GPIO_SetOutputPin(MAX_TC_CS_GPIO[i].gpio, MAX_TC_CS_GPIO[i].pin);
	}
	LL_GPIO_ResetOutputPin(AUX_SPI_SCK_GPIO_Port, AUX_SPI_SCK_Pin);

}


/**************************************************************************/
/*!
    @brief  Reads thermocouple measurement data from either MAX6675 or MAX31855 depending on the device configuration
    @param  DevNo  Number of the device to read.
    @returns int16_t Temperature in 1/8 °C steps; -1 on open thermocouple,
             -2 if DevNo is out of range.
*/
/**************************************************************************/
int16_t Read_TC_Eighths(uint8_t DevNo)
{
	if (DevNo >= MAX_TC_DEVICES) {
		return -2;
	}

	switch (TC_SensorConfig[DevNo]) {
		case TC_SENSOR_MAX6675:
			return Read_MAX6675_Eighths(DevNo);
		case TC_SENSOR_MAX31855:
			return Read_MAX31855_Eighths(DevNo);
		case TC_SENSOR_NONE:
		default:
			return 0;
	}
}

/**************************************************************************/
/*!
    @brief  Reads the temperature of the selected MAX6675 in 1/8 °C steps.
    @param  DevNo  Number of the device to read.
    @returns int16_t Temperature in 1/8 °C steps; -1 on open thermocouple,
             -2 if DevNo is out of range.
*/
/**************************************************************************/
int16_t Read_MAX6675_Eighths(uint8_t DevNo)
{
	uint16_t result = 0U;

	if (DevNo >= MAX_TC_DEVICES) {
		return -2;
	}

	LL_GPIO_ResetOutputPin(MAX_TC_CS_GPIO[DevNo].gpio, MAX_TC_CS_GPIO[DevNo].pin);

	for (uint8_t clk = 0U; clk < 16U; clk++) {
		result <<= 1;
		LL_GPIO_SetOutputPin(AUX_SPI_SCK_GPIO_Port, AUX_SPI_SCK_Pin);

		if (LL_GPIO_IsInputPinSet(AUX_SPI_MISO_GPIO_Port, AUX_SPI_MISO_Pin)) {
			result |= 1U;
		}

		LL_GPIO_ResetOutputPin(AUX_SPI_SCK_GPIO_Port, AUX_SPI_SCK_Pin);
	}

	LL_GPIO_SetOutputPin(MAX_TC_CS_GPIO[DevNo].gpio, MAX_TC_CS_GPIO[DevNo].pin);

	// Bit 2 (0x0004) indicates an open thermocouple input
	if ((result & 0x0004U) != 0U) {
		return -1;
	}

	// Raw value after shifting out 3 status/dummy bits is in 0.25 °C steps;
	// shift left by 1 to convert to 1/8 °C steps.
	const int16_t quarters = (int16_t)(result >> 3);
	return (int16_t)(quarters << 1);
}

/**************************************************************************/
/*!
    @brief  Reads the thermocouple temperature of the selected MAX31855
            in 1/8 °C steps (compatible with Read_MAX6675_Eighths).
    @param  DevNo  Number of the device to read.
    @returns int16_t Temperature in 1/8 °C steps; -1 on fault (OC/SCG/SCV),
             -2 if DevNo is out of range.
*/
/**************************************************************************/
int16_t Read_MAX31855_Eighths(uint8_t DevNo)
{
	uint32_t raw = 0U;

	if (DevNo >= MAX_TC_DEVICES) {
		return -2;
	}

	// Pull CS low to start 32-bit SPI frame
	LL_GPIO_ResetOutputPin(MAX_TC_CS_GPIO[DevNo].gpio, MAX_TC_CS_GPIO[DevNo].pin);

	for (uint8_t bit = 0U; bit < 32U; bit++) {
		raw <<= 1;
		LL_GPIO_SetOutputPin(AUX_SPI_SCK_GPIO_Port, AUX_SPI_SCK_Pin);

		if (LL_GPIO_IsInputPinSet(AUX_SPI_MISO_GPIO_Port, AUX_SPI_MISO_Pin)) {
			raw |= 1U;
		}

		LL_GPIO_ResetOutputPin(AUX_SPI_SCK_GPIO_Port, AUX_SPI_SCK_Pin);
	}

	// Always release CS before evaluating fault bits
	LL_GPIO_SetOutputPin(MAX_TC_CS_GPIO[DevNo].gpio, MAX_TC_CS_GPIO[DevNo].pin);

	// Bit 16 indicates a fault; bits 2..0 specify OC, SCG, and SCV
	if ((raw & 0x00010007U) != 0U) {
		return -1;
	}

	// Bits 31..18 hold signed 14-bit thermocouple temperature in 0.25 °C steps
	int32_t tc_quarters = (int32_t)(raw >> 18);
	if ((tc_quarters & 0x2000) != 0) {
		tc_quarters |= ~0x3FFF;
	}

	// Convert 0.25 °C steps to 1/8 °C steps with saturation to int16_t
	int32_t tc_eighths = tc_quarters * 2;
	if (tc_eighths > INT16_MAX) {
		return INT16_MAX;
	}
	if (tc_eighths < INT16_MIN) {
		return INT16_MIN;
	}

	return (int16_t)(tc_eighths);
}



