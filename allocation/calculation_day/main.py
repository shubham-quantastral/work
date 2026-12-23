from dotenv import load_dotenv
from calculate_in_days import run_day_calculations
from breadth_calculate import run_breadth_calculations
from rank_calculate import run_rank_calculations
from main_1h import run_1h_calculations
from entry_rank_calculate import run_entry_rank_calculations
from final_score_calculate import run_final_score_calculations
from backtest import run_backtest

load_dotenv()


def main():
    # run_day_calculations()
    # run_breadth_calculations()
    # run_rank_calculations()
    # run_1h_calculations()
    # run_entry_rank_calculations()
    # run_final_score_calculations()
    run_backtest()


if __name__ == "__main__":
    main()
