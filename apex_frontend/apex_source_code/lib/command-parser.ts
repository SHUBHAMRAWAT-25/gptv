/**

 * Utility functions for parsing NSEGPT command patterns from messages

 */



export interface FieldConfig {

 label: string;

 options: string[];

}



// Dynamic config structure - can have any number of fields

export type SummaryConfig = Record<string, FieldConfig | string>;



export interface ParsedCommand {

 type: 'summary_dialog';

 config: SummaryConfig;

 rawContent: string;

}



/**

 * Detects if a message contains an NSEGPT command pattern

 * Patterns: 

 * - <<NSEGPT_COMAND>> b'base64_encoded_json' (legacy format)

 * - <<NSEGPT_COMAND>> base64_encoded_json (new backend format)

 */

export function detectCommandPattern(content: string): boolean {

 return /<<NSEGPT_COMAND>>\s*(?:b'[^']+'|[A-Za-z0-9+/=]+)/.test(content);

}



/**

 * Parses a command pattern from message content

 * Returns null if no command is found

 * Handles both formats:

 * - <<NSEGPT_COMAND>> b'base64_encoded_json' (legacy format)

 * - <<NSEGPT_COMAND>> base64_encoded_json (new backend format)

 */

export function parseCommand(content: string): ParsedCommand | null {

 // Try legacy format first: <<NSEGPT_COMAND>> b'...'

 let match = content.match(/<<NSEGPT_COMAND>>\s*b'([^']+)'/);

 let base64String: string | null = null;

 

 // If not found, try new format: <<NSEGPT_COMAND>> base64_string (with optional whitespace)

 if (!match) {

  const newFormatMatch = content.match(/<<NSEGPT_COMAND>>\s+([A-Za-z0-9+/=\s]+)/);

  if (newFormatMatch) {

   // Clean up any whitespace from the base64 string

   base64String = newFormatMatch[1].replace(/\s+/g, '');

  }

 } else {

  base64String = match[1];

 }

 

 if (!base64String) {

  return null;

 }

 

 try {

  // Decode base64

  const decodedString = atob(base64String);

  

  // Parse JSON

  const config = JSON.parse(decodedString) as SummaryConfig;

  

  return {

   type: 'summary_dialog',

   config,

   rawContent: content,

  };

 } catch (error) {

  console.error('Error parsing command:', error);

  return null;

 }

}



/**

 * Parses command_text from API response

 * The API response contains command_text in base64 format

 * May include <<NSEGPT_COMAND>> pattern or be just base64

 * Handles both formats:

 * - <<NSEGPT_COMAND>> b'base64_encoded_json' (legacy format)

 * - <<NSEGPT_COMAND>> base64_encoded_json (new backend format)

 */

export function parseCommandFromResponse(commandText: string): ParsedCommand | null {

 try {

  let base64String = commandText;

  

  // Try legacy format first: <<NSEGPT_COMAND>> b'...'

  const legacyMatch = commandText.match(/<<NSEGPT_COMAND>>\s*b'([^']+)'/);

  if (legacyMatch) {

   base64String = legacyMatch[1];

  } else {

   // Try new format: <<NSEGPT_COMAND>> base64_string (with optional whitespace)

   const newFormatMatch = commandText.match(/<<NSEGPT_COMAND>>\s+([A-Za-z0-9+/=\s]+)/);

   if (newFormatMatch) {

    // Clean up any whitespace from the base64 string

    base64String = newFormatMatch[1].replace(/\s+/g, '');

   } else {

    // If no pattern, assume the entire string is base64 (after removing <<NSEGPT_COMAND>> if present)

    base64String = commandText.replace(/<<NSEGPT_COMAND>>\s*/, '').trim();

   }

  }

  

  // Decode base64

  const decodedString = atob(base64String);

  

  // Parse JSON

  const config = JSON.parse(decodedString) as SummaryConfig;

  

  return {

   type: 'summary_dialog',

   config,

   rawContent: commandText,

  };

 } catch (error) {

  console.error('Error parsing command from response:', error);

  return null;

 }

}



/**

 * Formats selected summary options into hint string

 * Format: "key1 - Selected Value | key2 - Selected Value | ..."

 * Dynamically formats based on the keys in selections object

 */

export function formatSummaryHint(selections: Record<string, string | string[]>): string {

 const parts: string[] = [];

 

 // Iterate over all keys in selections

 for (const [key, value] of Object.entries(selections)) {

  // Skip CONTROL_KEY as it's a system field and shouldn't be included in the hint

  if (key === 'CONTROL_KEY') {

   continue;

  }

  

  if (value) {

   // Handle both string and array values

   // For arrays (multi-select), join with comma and space

   const displayValue = Array.isArray(value) ? value.join(', ') : value;

   parts.push(`${key} - ${displayValue}`);

  }

 }

 

 return parts.join(' | ');

}



/**

 * Removes command pattern from message content for display

 * Handles both formats:

 * - <<NSEGPT_COMAND>> b'base64_encoded_json' (legacy format)

 * - <<NSEGPT_COMAND>> base64_encoded_json (new backend format)

 */

export function removeCommandFromContent(content: string): string {

 // Remove legacy format

 let cleaned = content.replace(/<<NSEGPT_COMAND>>\s*b'[^']+'/, '');

 // Remove new format

 cleaned = cleaned.replace(/<<NSEGPT_COMAND>>\s+[A-Za-z0-9+/=]+/, '');

 return cleaned.trim();

}



/**

 * Returns a default summary config for file upload scenarios

 */




/**

 * Checks if a field should be multi-select

 * Currently, summary_focus is multi-select, all others are single select

 */

export function isMultiSelectField(fieldKey: string): boolean {

 return fieldKey === 'summary_focus';

}



