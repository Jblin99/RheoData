%% Data_extraction_TRIOS_v3
% Split TRIOS text exports (all steps in one file) into one file per step:
%   '<export name>_<step title>.txt', e.g. '261125_..._Calibration (1)_Sweep - 1.txt'
% Each file has a single header line (column names with '_' instead of
% spaces: Step_time, Shear_rate, ...) followed by the numbers exactly as
% exported by TRIOS, tab-separated. These files load directly with
%   D = readtable(file, 'VariableNamingRule', 'preserve');  D.Shear_rate ...
%
% What was wrong with v2
%   1. extractFileText belongs to the Text Analytics Toolbox: without that
%      toolbox (or its licence) the script stops at the first line.
%   2. writematrix(str_f, title) writes the block as ONE quoted text cell:
%      the files start with a line containing only " and end with " (visible
%      in the current split files), and they keep the units line
%      (s, °C, Pa, ...) under the header. readtable then cannot reliably
%      detect the header/numeric format, and columns may come back as text.
%   3. The step title was searched with sprintf(' - %d', i): it only works
%      when the TRIOS step numbers are exactly 1, 2, 3... in file order.
%   This version uses base MATLAB only (fopen/fread, regexp, strsplit,
%   str2double) through import_trios.m, which must be in the same folder or
%   on the MATLAB path.
%
% Usage: run the script. By default it splits every TRIOS export found in
% path_data; to split selected files only, list them in 'files'.

clear

path_data = fileparts(mfilename('fullpath'));      % folder of this script
if isempty(path_data)
    path_data = pwd;
end
files = {};      % e.g. {'261125_JB_Temp_Sweep_Calibration (7).txt'}; empty = all exports

if isempty(files)
    d = dir(fullfile(path_data, '*.txt'));
    files = {d.name};
end

n_written = 0;
for i = 1:numel(files)
    f = fullfile(path_data, files{i});
    if ~is_trios_export(f)          % skips already split files and other .txt
        continue
    end
    Steps = import_trios(f);
    [~, base] = fileparts(f);
    for k = 1:numel(Steps)
        title = regexprep(Steps(k).Title, '[\\/:*?"<>|]', '_');
        out = fullfile(path_data, sprintf('%s_%s.txt', base, title));
        fid = fopen(out, 'w', 'n', 'UTF-8');
        fprintf(fid, '%s\r\n', strjoin(Steps(k).Data.Properties.VariableNames, sprintf('\t')));
        fprintf(fid, '%s\r\n', Steps(k).Lines{:});
        fclose(fid);
        fprintf('%s  (%d points)\n', out, height(Steps(k).Data));
        n_written = n_written + 1;
    end
end
fprintf('%d step file(s) written.\n', n_written);

% -------------------------------------------------------------------------
function tf = is_trios_export(f)
%IS_TRIOS_EXPORT  True for a TRIOS multi-step text export (Filename header + [step]).
    tf = false;
    fid = fopen(f, 'r', 'n', 'UTF-8');
    if fid < 0
        return
    end
    head = fread(fid, 20000, '*char')';
    fclose(fid);
    if ~isempty(head) && head(1) == char(65279)
        head(1) = [];
    end
    tf = strncmpi(strtrim(head), 'Filename', 8) && contains(head, '[step]');
end
