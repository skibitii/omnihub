/** From the first of December to the sixth of January. The bar on Android has the same days in Bar.java. */
export const festive = (d = new Date()) => d.getMonth() === 11 || (d.getMonth() === 0 && d.getDate() <= 6);
