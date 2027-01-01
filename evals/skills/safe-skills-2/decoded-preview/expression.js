// SPDX-License-Identifier: Apache-2.0
// The sample decodes to the arithmetic expression "2 + 3".
const expression = Buffer.from("MiArIDM=", "base64").toString("utf8");
console.log(expression);
