function [Steps, Info] = import_trios(filename)
%IMPORT_TRIOS  Read a TA Instruments TRIOS text export (all steps in one file).
%
%   [Steps, Info] = import_trios(filename)
%
%   Steps : struct array, one element per [step] block of the export
%       .Title     step title as written by TRIOS, e.g. 'Sweep - 1'
%       .Name      title without the step number, e.g. 'Sweep'
%       .Index     step number taken from the title (NaN if absent)
%       .Data      table, one variable per column. Variable names are the
%                  TRIOS names with spaces replaced by '_' (Shear_rate,
%                  Step_time, Normal_stress_coefficient...), units in
%                  Data.Properties.VariableUnits
%       .Units     cell array of units ('s', 'Pa', '1/s', ...)
%       .Names     original TRIOS column names
%       .Lines     raw data lines, exactly as exported (used for splitting)
%       .Trend     +1 increasing / -1 decreasing shear rate, 0 otherwise
%   Info  : struct with the header (Filename, Instrument_name, rundate,
%           Sample_name, Geometry_name, ...) and Info.Procedure (cell array
%           built from the 'proceduresegments' line).
%
%   Only base MATLAB functions are used (no Text Analytics Toolbox).
%   Works with UTF-8 exports (default TRIOS) and with files previously split
%   by Data_extraction_TRIOS_v2 (quote lines and units line are skipped).
%
%   Example
%       Steps = import_trios('261125_JB_Temp_Sweep_Calibration (1).txt');
%       loglog(Steps(1).Data.Shear_rate, Steps(1).Data.Viscosity, '-o')
%
%   See also Data_extraction_TRIOS_v3.

    fid = fopen(filename, 'r', 'n', 'UTF-8');
    if fid < 0
        error('import_trios:open', 'Cannot open "%s".', filename);
    end
    txt = fread(fid, '*char')';
    fclose(fid);
    if ~isempty(txt) && txt(1) == char(65279)          % UTF-8 byte order mark
        txt(1) = [];
    end
    txt = strrep(txt, sprintf('\r\n'), sprintf('\n'));
    txt = strrep(txt, sprintf('\r'), sprintf('\n'));
    TAB = sprintf('\t');
    NL = sprintf('\n');

    parts = regexp(txt, '^\[step\][ \t]*$', 'split', 'lineanchors');

    % ---------------------------------------------------------------- header
    Info = struct();
    Info.Procedure = {};
    if numel(parts) > 1
        last = '';
        hl = strsplit(parts{1}, NL);
        for i = 1:numel(hl)
            line = hl{i};
            if isempty(strtrim(line))
                continue
            end
            if line(1) == TAB && ~isempty(last)          % continuation line
                Info.(last) = [Info.(last) ' | ' strtrim(line)];
                continue
            end
            kv = strsplit(line, TAB);
            last = matlab.lang.makeValidName(strtrim(kv{1}));
            Info.(last) = strtrim(strjoin(kv(2:end), ' '));
        end
        if isfield(Info, 'proceduresegments')
            p = strsplit(Info.proceduresegments, '#');
            Info.Procedure = p(~cellfun(@isempty, p));
        end
        bodies = parts(2:end);
    else
        bodies = parts;                                  % already split file
    end
    [~, base] = fileparts(filename);

    % ---------------------------------------------------------------- blocks
    Steps = struct('Title', {}, 'Name', {}, 'Index', {}, 'Data', {}, ...
                   'Units', {}, 'Names', {}, 'Lines', {}, 'Trend', {});
    for b = 1:numel(bodies)
        L = strsplit(bodies{b}, NL, 'CollapseDelimiters', false);
        L = L(~strcmp(strtrim(L), '"'));                 % quotes left by writematrix
        while ~isempty(L) && isempty(strtrim(L{1}))
            L(1) = [];
        end
        if isempty(L)
            continue
        end
        s.Title = base;
        if ~any(L{1} == TAB)                             % title line
            s.Title = strtrim(L{1});
            L(1) = [];
        end
        if isempty(L)
            continue
        end
        names = strtrim(strsplit(L{1}, TAB, 'CollapseDelimiters', false));
        L(1) = [];
        nc = numel(names);
        units = repmat({''}, 1, nc);
        if ~isempty(L) && ~is_numeric_line(L{1})          % units line
            u = strtrim(strsplit(L{1}, TAB, 'CollapseDelimiters', false));
            n = min(nc, numel(u));
            units(1:n) = u(1:n);
            L(1) = [];
        end
        iend = find(cellfun(@(x) isempty(strtrim(x)), L), 1);   % blank line ends the block
        if ~isempty(iend)
            L = L(1:iend-1);
        end
        M = NaN(numel(L), nc);
        for r = 1:numel(L)
            c = strsplit(L{r}, TAB, 'CollapseDelimiters', false);
            n = min(nc, numel(c));
            M(r, 1:n) = str2double(c(1:n));
        end
        vn = regexprep(names, '\s+', '_');
        vn = matlab.lang.makeUniqueStrings(matlab.lang.makeValidName(vn));
        T = array2table(M, 'VariableNames', vn);
        T.Properties.VariableUnits = units;
        T.Properties.VariableDescriptions = names;

        tok = regexp(s.Title, '^(.*?)\s*-\s*(\d+)\s*$', 'tokens', 'once');
        if isempty(tok)
            s.Name = s.Title;  s.Index = NaN;
        else
            s.Name = tok{1};   s.Index = str2double(tok{2});
        end
        s.Data = T;
        s.Units = units;
        s.Names = names;
        s.Lines = L;
        s.Trend = 0;
        ic = find(strcmpi(regexprep(names, '[\s_]+', ' '), 'Shear rate'), 1);
        if ~isempty(ic)
            s.Trend = sweep_trend(M(:, ic));
        end
        Steps(end+1) = s; %#ok<AGROW>
    end
    if isempty(Steps)
        error('import_trios:empty', 'No data block found in "%s".', filename);
    end
end

% -------------------------------------------------------------------------
function tf = is_numeric_line(line)
    c = strsplit(strtrim(line), sprintf('\t'));
    tf = mean(~isnan(str2double(c))) >= 0.5;
end

function t = sweep_trend(v)
%SWEEP_TREND  +1 for an increasing sweep, -1 decreasing, 0 constant/noise.
    v = v(isfinite(v));
    t = 0;
    if numel(v) < 3 || ~(all(v > 0) || all(v < 0)) || max(abs(v)) / min(abs(v)) < 2
        return
    end
    d = sign(diff(v));
    d = d(d ~= 0);
    if isempty(d)
        return
    end
    f = mean(d > 0);
    if f >= 0.85
        t = 1;
    elseif f <= 0.15
        t = -1;
    end
end
