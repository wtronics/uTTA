/*
 * MAX6675.h
 *
 *  Created on: Apr 24, 2023
 *      Author: wtronics
 */

#ifndef INC_MAX6675_H_
#define INC_MAX6675_H_

#ifdef __cplusplus
extern "C" {
#endif

#include "config_parameters.h"
#include "gpio_definition.h"

typedef struct {
 GPIO_TypeDef* gpio;
 uint16_t pin;
} max_tc_dev_pin_t;

const max_tc_dev_pin_t MAX_TC_CS_GPIO[MAX_TC_DEVICES] = {{ AUX_SPI_TC0_CSN_GPIO_Port, AUX_SPI_TC0_CSN_Pin },
														  { AUX_SPI_TC1_CSN_GPIO_Port, AUX_SPI_TC1_CSN_Pin },
														  { AUX_SPI_TC2_CSN_GPIO_Port, AUX_SPI_TC2_CSN_Pin },
														  { AUX_SPI_TC3_CSN_GPIO_Port, AUX_SPI_TC3_CSN_Pin }};


void Init_MAX6675(void);					// Initialization routine for MAX6675 Type K converters
int16_t Read_MAX6675_Eighths(uint8_t DevNo);		// Reads the temperature of the selected MAX6675
int16_t Read_MAX31855_Eighths(uint8_t DevNo);		// Reads the temperature of the selected MAX31855
int16_t Read_TC_Eighths(uint8_t DevNo);				// Reads the temperature from one of the MAX devices
/**************************************************************************/
/*!
    @brief  Converts a MAX6675 or MAX31855 1/8 °C reading into floating-point °C.
    @param  temp_eighths  Temperature in 1/8 °C steps (or error code < 0).
    @returns float Temperature in °C, or the negative error code as float.
*/
/**************************************************************************/
static inline float MAX_TC_EighthsToFloat(int16_t temp_eighths)
{
	if (temp_eighths < 0) {
		return (float)temp_eighths;
	}
	return (float)temp_eighths / 8.0f;
}



#ifdef __cplusplus
}
#endif

#endif /* INC_MAX6675_H_ */
